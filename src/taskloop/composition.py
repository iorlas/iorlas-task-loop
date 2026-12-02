"""Construct the factory's operations over the real boundaries: per-thread shared writers on factory.db (sqlite_store),
real Git views (`git_views`), the slot file port (`slot_files`), owned-process observations (`owned_processes`), the
tracker client (`tracker_client`), the agent run and wall clock."""

import os
import shutil
import sqlite3
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from any_agent import Harness, LaunchSpec, RunHooks, RunOutcome, run
from sqlite_store import Store
from stream_proc import group_alive, observe_owned, popen_registered

from taskloop import slot_lock
from taskloop.admit import AttemptAdmission
from taskloop.admit_chain import ChainAdmission, NextAdmission
from taskloop.agent_credentials import machine_credentials, scrubbed
from taskloop.agents.launch import AgentLaunch, Credentials
from taskloop.answer_repair import AnswerRepair
from taskloop.answer_repair_store import AnswerRepairStore
from taskloop.attempt import Attempts
from taskloop.attempt_reads import StoreConnection
from taskloop.attempt_store import AttemptReads, AttemptStore, configure_registration
from taskloop.attempt_types import Admission, AttemptKey, Checkouts, Observe, SlotFiles
from taskloop.check_admit import ChecksAdmission
from taskloop.check_release import ChecksRelease
from taskloop.check_store import CheckStore
from taskloop.checks import Block, BlockPorts
from taskloop.command_sink import WatchedHooks
from taskloop.commit import FactoryCommit
from taskloop.discussion import Discussion
from taskloop.engine_digest import installed_digest
from taskloop.environment import EnvironmentPorts, Preparation, SlotProfiles
from taskloop.evidence_files import EvidenceFiles
from taskloop.factory_schema import SCHEMA
from taskloop.git_views import GitProfileFiles, GitViews
from taskloop.hold_store import HoldStore
from taskloop.ids import Ids, NativeIds
from taskloop.launch import CHECK_ENTRY_MODULE, Launcher
from taskloop.merge.prepare import SourcePreparation
from taskloop.operation_evidence import OperationKind, OperationObserver
from taskloop.owned_processes import entry_seen, setup_seen, worker_gone
from taskloop.publish import BranchPublish
from taskloop.recovery.complete_attempt import CapturedCompletion
from taskloop.recovery.continue_attempt import Continuation
from taskloop.recovery.launch import RecoveryLaunch
from taskloop.recovery.models import Claim, ClaimState
from taskloop.recovery.native import NativeContinuation
from taskloop.recovery.observe import NativeProcesses
from taskloop.recovery.recover import Recovery
from taskloop.recovery.store import RecoveryStore
from taskloop.setup_store import SetupSeen, SetupStore
from taskloop.slot_env import RealEnvFiles, sandbox_probe, setup_process
from taskloop.slot_files import RealSlotFiles
from taskloop.slot_release import Scratch, SlotRelease
from taskloop.slots import Adopted, NotAdopted, SlotGit, adopt
from taskloop.slots_store import SlotsStore
from taskloop.tracker_client import inspect_tracker_task, tracker_claims, tracker_discussion, tracker_recovery_claim


def _registration(database: Path, store: Store | None = None) -> tuple[Store, Callable[[], sqlite3.Connection | None]]:
    """The registration store, whose connections wait at most REGISTRATION_BUSY_MS for the write lock (every other write
    keeps the library's 5 s), and its connection."""
    registration = store if store is not None else Store(SCHEMA)

    def bounded() -> sqlite3.Connection | None:
        con = registration.shared_rw(database)
        if con is not None:
            configure_registration(con)
        return con

    return registration, bounded


def _environment(setup: SetupStore, database: Path, artifacts: Path, views: GitViews) -> Preparation:
    """The slot environment's real ports: real Git, files, the registered start, the process table and the probe."""
    return Preparation(
        EnvironmentPorts(
            setup,
            views.checkouts,
            views.slot_profiles,
            RealEnvFiles(),
            setup_process,
            setup_seen,
            group_alive,
            EvidenceFiles(artifacts),
            time.time,
            sys.platform,
            shutil.rmtree.avoids_symlink_attacks,
            sandbox_probe,
            (artifacts.absolute(), database.absolute().parent),
        )
    )


def open_recovery_registration(database: Path) -> RecoveryStore:
    """The bounded registration writer for a caller holding a durable recovery execution intent."""
    registration, bounded = _registration(database)
    return RecoveryStore(bounded, registration.begin_immediate)


def _run(harness: Harness, spec: LaunchSpec, timeout: float, hooks: RunHooks | None) -> RunOutcome:
    """The shelf's `run`, with the live sink the attempt's hooks carry (`command_sink.WatchedHooks`)."""
    return run(harness, spec, timeout, hooks, live=hooks.live if isinstance(hooks, WatchedHooks) else None)


def open_continuation(
    database: Path,
    artifacts: Path,
    views: GitViews,
    claim: Callable[[Admission], Claim] | None = None,
    credentials: Credentials = machine_credentials,
) -> Continuation:
    """Saved-session continuation with native observations and an injected, read-only claim observation."""
    store = Store(SCHEMA)
    attempts = open_attempts(database, artifacts, views, credentials)
    recovery = Recovery(
        RecoveryStore(lambda: store.shared_rw(database), store.begin_immediate),
        NativeProcesses(),
        claim or _recovery_claim(attempts.store),
        slot_lock.hold,
        time.time,
        NativeIds(),
    )
    return Continuation(recovery, attempts, NativeContinuation(attempts, open_recovery_registration(database)))


def _recovery_claim(attempts: AttemptStore) -> Callable[[Admission], Claim]:
    def claim(admission: Admission) -> Claim:
        root = attempts.tracker_root(admission.key)
        if root is None:
            return Claim(state=ClaimState.UNKNOWN, explanation="The saved attempt has no bound task tracker.")
        return tracker_recovery_claim(Path(root))(admission)

    return claim


def open_completion(database: Path, artifacts: Path, views: GitViews) -> CapturedCompletion:
    attempts = open_attempts(database, artifacts, views)
    holds = HoldStore(attempts.store.connect, attempts.store.begin)
    return CapturedCompletion(attempts, holds, slot_lock.hold, entry_seen)


def open_attempts(database: Path, artifacts: Path, views: GitViews, credentials: Credentials = machine_credentials) -> Attempts:
    """Real wiring: released run, per-thread shared writers on factory.db, monotonic execution allowance.

    The harness registration write goes through its own store's bounded connections (`_registration`)."""
    store, (registration, bounded) = Store(SCHEMA), _registration(database)
    setup = SetupStore(lambda: store.shared_rw(database), store.begin_immediate, AttemptReads(bounded, registration.begin_immediate))
    attempts = AttemptStore(lambda: store.shared_rw(database), store.begin_immediate)
    environment = _environment(setup, database, artifacts, views)
    agent, evidence = AgentLaunch(credentials, ids=NativeIds()), EvidenceFiles(artifacts)
    return Attempts(
        attempts,
        evidence,
        agent,
        _run,
        time.time,
        views.checkouts,
        RealSlotFiles(),
        monotonic=time.monotonic,
        registration_store=AttemptStore(bounded, registration.begin_immediate),
        environment=environment,
        discussion=open_discussion(database, store).for_task,
        source_preparation=SourcePreparation(
            attempts, views.checkouts, views.remotes, RealSlotFiles(), time.time, environment, agent, evidence, _run, worker_gone
        ),
    )


@dataclass(frozen=True)
class Checking:
    """What a checks attempt's entry (`check_entry`) works with: its store and its setup runs' store, its evidence, the
    Git views and slot file port, the profile port on a slot's pinned view, the slot environment (setup without a
    probe), the block, the process-table observations of a registered command and entry, the scratch's emptying, the
    clock and the scrubbed environment every setup and check command gets (`agent_credentials.scrubbed`, read when the
    slot is set up: a fault there is the entry's counted `fault:CredentialsUnavailable`)."""

    store: CheckStore
    setups: SetupStore
    files: EvidenceFiles
    checkouts: Checkouts
    slot_files: SlotFiles
    profiles: SlotProfiles
    preparation: Preparation
    block: Block
    seen: SetupSeen
    entry_seen: Observe
    scratch: Scratch
    clock: Callable[[], float]
    environ: Callable[[], Mapping[str, str]]
    ids: Ids


def open_checking(
    database: Path, artifacts: Path, views: GitViews, store: Store | None = None, registration: Store | None = None
) -> Checking:
    """Real wiring of the checks entry: per-thread shared writers on factory.db (each command's identity through the
    bounded registration connections), real Git, files and processes, wall clock, this process's scrubbed environment."""
    store = store if store is not None else Store(SCHEMA)
    registration, bounded = _registration(database, registration)
    registering = StoreConnection(bounded, registration.begin_immediate)
    setup = SetupStore(lambda: store.shared_rw(database), store.begin_immediate, AttemptReads(bounded, registration.begin_immediate))
    return Checking(
        CheckStore(lambda: store.shared_rw(database), store.begin_immediate, registering),
        setup,
        EvidenceFiles(artifacts),
        views.checkouts,
        RealSlotFiles(),
        views.slot_profiles,
        _environment(setup, database, artifacts, views),
        Block(BlockPorts(setup_process, group_alive, time.time)),
        setup_seen,
        entry_seen,
        RealEnvFiles().empty_scratch,
        time.time,
        lambda: scrubbed(os.environ),
        ids=NativeIds(),
    )


def real_slots(views: GitViews) -> SlotGit:
    """Real Git views and the real slot file port: how a slot is observed and adopted."""
    return SlotGit(views.checkouts, RealSlotFiles())


def _operation_observer(artifacts: Path, key: AttemptKey, kind: OperationKind) -> OperationObserver:
    # Resolve the artifact root inside the isolated observation, too.
    return EvidenceFiles(artifacts).observe_operation(key, kind, clock=time.monotonic, wall=time.time, ids=NativeIds())


def open_factory_commit(database: Path, store: Store, views: GitViews, artifacts: Path) -> FactoryCommit:
    """Real wiring for on-demand factory commit (`tl step commit`, a repeat's commit): a shared writer of `store` (the caller
    closes it) on factory.db, real Git, wall clock, its Git writes under the slot's custody lock."""
    writer = AttemptStore(lambda: store.shared_rw(database), store.begin_immediate)
    timing = partial(_operation_observer, artifacts)
    return FactoryCommit(writer, views.checkouts, RealSlotFiles(), worker_gone, time.time, slot_lock.hold, ids=NativeIds(), timing=timing)


def open_releaser(database: Path, store: Store, views: GitViews) -> SlotRelease:
    """Real wiring for `tl step release` and the release after `tl step commit`: a shared writer of `store` (the caller
    closes it) on factory.db, real Git, the entry and worker observations, the park under the slot's custody lock, the
    tracker's fenced unclaim, wall clock."""
    writer = AttemptStore(lambda: store.shared_rw(database), store.begin_immediate)
    return SlotRelease(
        writer,
        views.checkouts,
        RealSlotFiles(),
        entry_seen,
        worker_gone,
        slot_lock.custody,
        tracker_claims().unclaim,
        time.time,
        setup_seen,
        RealEnvFiles().empty_scratch,
        HoldStore(lambda: store.shared_rw(database), store.begin_immediate),
        ids=NativeIds(),
    )


def open_publisher(database: Path, store: Store, views: GitViews, artifacts: Path) -> BranchPublish:
    """Real wiring for `tl step publish` and the publication after `tl step commit`: a shared writer of `store` (the caller
    closes it) on factory.db, the remote-capable Git view, the real slot file port, wall clock."""
    timing = partial(_operation_observer, artifacts)
    return BranchPublish(
        AttemptStore(lambda: store.shared_rw(database), store.begin_immediate),
        views.remotes,
        RealSlotFiles(),
        time.time,
        ids=NativeIds(),
        timing=timing,
    )


def open_launcher(database: Path, artifacts: Path, views: GitViews) -> Launcher:
    """Real wiring: the released registered start and owned-process observation, this interpreter, wall-clock deadlines.

    The database path is made absolute here: the entry refuses a relative one, after its registration would commit."""
    registration = open_recovery_registration(database.absolute())
    recovery = Recovery(registration, NativeProcesses(), _recovery_claim(registration.attempts), slot_lock.hold, time.time, NativeIds())
    return Launcher(
        database.absolute(),
        EvidenceFiles(artifacts),
        time.time,
        popen_registered,
        observe_owned,
        sys.executable,
        read_seconds=views.read_seconds,
        ids=NativeIds(),
        environment=dict(os.environ),
        recovery=RecoveryLaunch(recovery),
    )


def open_checks_launcher(database: Path, artifacts: Path, views: GitViews) -> Launcher:
    """`open_launcher` for checks attempts: `CheckStore`'s attempts and registration, the checks entry module."""
    files = EvidenceFiles(artifacts)
    timing = partial(files.observe_operation, clock=time.monotonic, wall=time.time, ids=NativeIds())
    return Launcher(
        database.absolute(),
        files,
        time.time,
        popen_registered,
        observe_owned,
        sys.executable,
        CheckStore,
        CHECK_ENTRY_MODULE,
        read_seconds=views.read_seconds,
        ids=NativeIds(),
        environment=dict(os.environ),
        timing=timing,
    )


def adopt_slots(database: Path, checkout: Path, root: Path, count: int, git: SlotGit) -> tuple[Adopted | NotAdopted, ...]:
    """Adopt worktrees a person already made with `git worktree add --detach <root>/<repo name>/sN`; creates none. `git` is how a slot is
    observed (`real_slots`)."""
    store = Store(SCHEMA)
    try:
        repo = git.checkouts(checkout.expanduser().resolve())
        return adopt(SlotsStore(lambda: store.shared_rw(database), store.begin_immediate), repo, git, root, count)
    finally:
        store.close_shared()


def open_discussion(database: Path, store: Store) -> Discussion:
    holds = HoldStore(lambda: store.shared_rw(database), store.begin_immediate)
    return Discussion(tracker_discussion, holds.latest, inspect_tracker_task, holds.last_start)


def open_admission(database: Path, artifacts: Path, views: GitViews, store: Store | None = None) -> AttemptAdmission:
    """Real wiring: per-thread shared writers on factory.db, the tracker claim, the real Git boundary, wall-clock deadlines."""
    store = store if store is not None else Store(SCHEMA)
    claims = tracker_claims()
    return AttemptAdmission(
        lambda: store.shared_rw(database),
        store.begin_immediate,
        EvidenceFiles(artifacts),
        inspect_tracker_task,
        views.checkouts,
        claims.claim,
        claims.unclaim,
        time.time,
        slot_lock.probe,
        RealSlotFiles(),
        discussion=open_discussion(database, store).collect,
        ids=NativeIds(),
        engine=installed_digest(),
    )


def open_chain(database: Path, artifacts: Path, views: GitViews, store: Store | None = None) -> ChainAdmission:
    """Real wiring of the admissions that continue a task: per-thread shared writers on factory.db, wall-clock deadlines."""
    store = store if store is not None else Store(SCHEMA)
    return ChainAdmission(
        lambda: store.shared_rw(database),
        store.begin_immediate,
        EvidenceFiles(artifacts),
        time.time,
        views.checkouts,
        RealSlotFiles(),
        ids=NativeIds(),
        engine=installed_digest(),
    )


def open_answer_repair(database: Path, artifacts: Path, store: Store | None = None) -> AnswerRepair:
    """Repair admission shares the attempt lifecycle; dispatch uses the ordinary launcher and continuation."""
    store = store if store is not None else Store(SCHEMA)
    return AnswerRepair(
        AnswerRepairStore(lambda: store.shared_rw(database), store.begin_immediate),
        EvidenceFiles(artifacts),
        NativeProcesses(),
        slot_lock.hold,
        time.time,
        ids=NativeIds(),
        engine=installed_digest(),
    )


def open_advance(database: Path, artifacts: Path, views: GitViews, store: Store | None = None) -> NextAdmission:
    """Real wiring of a step's advance: per-thread shared writers on factory.db, the task read (status and assignee),
    the real Git boundary and slot lock probe, wall-clock deadlines; no claim."""
    store = store if store is not None else Store(SCHEMA)
    return NextAdmission(
        lambda: store.shared_rw(database),
        store.begin_immediate,
        EvidenceFiles(artifacts),
        inspect_tracker_task,
        views.checkouts,
        time.time,
        slot_lock.probe,
        RealSlotFiles(),
        discussion=open_discussion(database, store).collect,
        ids=NativeIds(),
        engine=installed_digest(),
    )


def open_checks_admission(database: Path, views: GitViews, store: Store | None = None) -> ChecksAdmission:
    """Real wiring of a checks attempt's admission (an advance to the check step, or a re-run): per-thread shared writers
    on factory.db, the task read, the real Git boundary and slot lock probe, the profile read on the person's checkout,
    wall-clock deadlines; no claim, no input file."""
    store = store if store is not None else Store(SCHEMA)
    return ChecksAdmission(
        lambda: store.shared_rw(database),
        store.begin_immediate,
        inspect_tracker_task,
        views.checkouts,
        time.time,
        slot_lock.probe,
        RealSlotFiles(),
        partial(GitProfileFiles, repos=views.checkouts),
        ids=NativeIds(),
    )


def open_checks_releaser(database: Path, store: Store, views: GitViews) -> ChecksRelease:
    """Real wiring for `tl step release` of a checks attempt: a shared writer of `store` (the caller closes it) on
    factory.db, real Git, the entry and command observations, the reset and park under the slot's custody lock, wall clock;
    no tracker call."""
    writer = CheckStore(lambda: store.shared_rw(database), store.begin_immediate)
    return ChecksRelease(
        writer,
        views.checkouts,
        RealSlotFiles(),
        entry_seen,
        slot_lock.custody,
        time.time,
        setup_seen,
        RealEnvFiles().empty_scratch,
        ids=NativeIds(),
    )
