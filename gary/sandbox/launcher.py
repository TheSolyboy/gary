"""Apply a Landlock ruleset, then exec the command. Standard library only.

Gary runs this as ``python3 -I -S launcher.py <spec-json> <shell> -c <command>`` for every
terminal command when the sandbox is on (gary.sandbox). It must not import Gary: it runs in a
fresh interpreter with no site packages, so it starts in a few milliseconds.

Landlock only grants access; it can't deny inside a tree it granted. To keep a path out, this
walks from ``/`` down to each protected path and, at every level, grants each sibling of the next
step (enumerated now), so the protected entries are the only ones left without a rule. The
directories on the way down get READ_DIR only: a command can list them, but it can't create,
remove or rename entries directly in them, and it can't open the protected entries at all.
Read-only paths get READ_FILE (and READ_DIR for a directory).

The spec: {"protect": [real paths], "readonly": [real paths]}. If Landlock is missing or
something fails, the launcher exits 126 with a message on stderr and runs nothing, so a
sandbox that was asked for never silently turns into no sandbox.

With ``"reading": true`` (a read-only spoken turn, gary/agent/voice.py) the command may only
read: everything it may reach gets read and execute rights, ``/dev/null`` and the spec's
``"scratch"`` folder are the only places it may write, TCP is refused (Landlock ABI 4), every
capability is dropped, and a seccomp filter (``reading_filter``) refuses the system calls that
change something without opening a file for writing: sockets, signals to other processes,
ptrace, metadata, IPC, io_uring, namespaces, mounts and the rest listed below.
"""

import ctypes
import json
import os
import platform
import sys

SYS_CREATE_RULESET = 444  # the same number on x86_64 and the generic table (arm64, riscv)
SYS_ADD_RULE = 445
SYS_RESTRICT_SELF = 446
CREATE_RULESET_VERSION = 1
RULE_PATH_BENEATH = 1
PR_SET_NO_NEW_PRIVS = 38

EXECUTE = 1 << 0
WRITE_FILE = 1 << 1
READ_FILE = 1 << 2
READ_DIR = 1 << 3
REMOVE_DIR = 1 << 4
REMOVE_FILE = 1 << 5
MAKE_CHAR = 1 << 6
MAKE_DIR = 1 << 7
MAKE_REG = 1 << 8
MAKE_SOCK = 1 << 9
MAKE_FIFO = 1 << 10
MAKE_BLOCK = 1 << 11
MAKE_SYM = 1 << 12
REFER = 1 << 13  # ABI 2
TRUNCATE = 1 << 14  # ABI 3
IOCTL_DEV = 1 << 15  # ABI 5

FILE_RIGHTS = EXECUTE | WRITE_FILE | READ_FILE | TRUNCATE | IOCTL_DEV
READS = EXECUTE | READ_FILE | READ_DIR
NET_BIND_TCP = 1 << 0  # ABI 4
NET_CONNECT_TCP = 1 << 1

# seccomp, for "reading" ----------------------------------------------------------------------

PR_SET_SECCOMP = 22
SECCOMP_MODE_FILTER = 2
RET_ALLOW = 0x7FFF0000
RET_ERRNO = 0x00050000
EPERM, ENOSYS = 1, 38
AUDIT_ARCH = {"x86_64": 0xC000003E, "aarch64": 0xC00000B7}
X32_BIT = 0x40000000
# classic BPF
LD_W_ABS = 0x20
JEQ_K, JSET_K = 0x15, 0x45
RET_K = 0x06

# Syscall numbers, checked against the kernel headers by tests/test_voice_read_only.py.
# fmt: off
SYSCALLS = {
    "x86_64": {
        "socket": 41, "kill": 62, "tkill": 200, "tgkill": 234, "rt_sigqueueinfo": 129,
        "rt_tgsigqueueinfo": 297, "pidfd_send_signal": 424, "ptrace": 101, "process_vm_readv": 310,
        "process_vm_writev": 311, "chmod": 90, "fchmod": 91, "fchmodat": 268, "fchmodat2": 452,
        "chown": 92, "fchown": 93, "lchown": 94, "fchownat": 260, "utime": 132, "utimes": 235,
        "utimensat": 280, "futimesat": 261, "setxattr": 188, "lsetxattr": 189, "fsetxattr": 190,
        "removexattr": 197, "lremovexattr": 198, "fremovexattr": 199, "truncate": 76, "shmget": 29,
        "shmat": 30, "shmctl": 31, "semget": 64, "semop": 65, "semctl": 66, "semtimedop": 220,
        "msgget": 68, "msgsnd": 69, "msgrcv": 70, "msgctl": 71, "mq_open": 240, "mq_unlink": 241,
        "mq_timedsend": 242, "mq_notify": 244, "io_uring_setup": 425, "io_uring_enter": 426,
        "io_uring_register": 427, "unshare": 272, "setns": 308, "clone": 56, "clone3": 435,
        "keyctl": 250, "add_key": 248, "request_key": 249, "bpf": 321, "perf_event_open": 298,
        "mount": 165, "umount2": 166, "pivot_root": 155, "chroot": 161, "open_tree": 428,
        "move_mount": 429, "fsopen": 430, "fsconfig": 431, "fsmount": 432, "fspick": 433,
        "mount_setattr": 442, "setpriority": 141, "ioprio_set": 251, "sched_setparam": 142,
        "sched_setscheduler": 144, "sched_setaffinity": 203, "sched_setattr": 314, "prlimit64": 302,
        "fcntl": 72, "ioctl": 16, "flock": 73, "reboot": 169, "init_module": 175,
        "finit_module": 313, "delete_module": 176, "kexec_load": 246, "kexec_file_load": 320,
        "settimeofday": 164, "clock_settime": 227, "clock_adjtime": 305, "adjtimex": 159,
        "swapon": 167, "swapoff": 168, "acct": 163, "sethostname": 170, "setdomainname": 171,
        "quotactl": 179, "pidfd_getfd": 438, "process_madvise": 440, "process_mrelease": 448,
        "migrate_pages": 256, "move_pages": 279, "vhangup": 153, "open_by_handle_at": 304,
        "fanotify_init": 300, "fanotify_mark": 301, "iopl": 172, "ioperm": 173, "setsid": 112,
        "setpgid": 109,
    },
    "aarch64": {
        "socket": 198, "kill": 129, "tkill": 130, "tgkill": 131, "rt_sigqueueinfo": 138,
        "rt_tgsigqueueinfo": 240, "pidfd_send_signal": 424, "ptrace": 117, "process_vm_readv": 270,
        "process_vm_writev": 271, "fchmod": 52, "fchmodat": 53, "fchmodat2": 452, "fchown": 55,
        "fchownat": 54, "utimensat": 88, "setxattr": 5, "lsetxattr": 6, "fsetxattr": 7,
        "removexattr": 14, "lremovexattr": 15, "fremovexattr": 16, "truncate": 45, "shmget": 194,
        "shmat": 196, "shmctl": 195, "semget": 190, "semop": 193, "semctl": 191, "semtimedop": 192,
        "msgget": 186, "msgsnd": 189, "msgrcv": 188, "msgctl": 187, "mq_open": 180,
        "mq_unlink": 181, "mq_timedsend": 182, "mq_notify": 184, "io_uring_setup": 425,
        "io_uring_enter": 426, "io_uring_register": 427, "unshare": 97, "setns": 268, "clone": 220,
        "clone3": 435, "keyctl": 219, "add_key": 217, "request_key": 218, "bpf": 280,
        "perf_event_open": 241, "mount": 40, "umount2": 39, "pivot_root": 41, "chroot": 51,
        "open_tree": 428, "move_mount": 429, "fsopen": 430, "fsconfig": 431, "fsmount": 432,
        "fspick": 433, "mount_setattr": 442, "setpriority": 140, "ioprio_set": 30,
        "sched_setparam": 118, "sched_setscheduler": 119, "sched_setaffinity": 122,
        "sched_setattr": 274, "prlimit64": 261, "fcntl": 25, "ioctl": 29, "flock": 32,
        "reboot": 142, "init_module": 105, "finit_module": 273, "delete_module": 106,
        "kexec_load": 104, "kexec_file_load": 294, "settimeofday": 170, "clock_settime": 112,
        "clock_adjtime": 266, "adjtimex": 171, "swapon": 224, "swapoff": 225, "acct": 89,
        "sethostname": 161, "setdomainname": 162, "quotactl": 60, "pidfd_getfd": 438,
        "process_madvise": 440, "process_mrelease": 448, "migrate_pages": 238, "move_pages": 239,
        "vhangup": 58, "open_by_handle_at": 265, "fanotify_init": 262, "fanotify_mark": 263,
        "setsid": 157, "setpgid": 154,
    },
}
# refused whatever their arguments
REFUSED_CALLS = (
    "ptrace", "process_vm_readv", "process_vm_writev", "chmod", "fchmod", "fchmodat", "fchmodat2",
    "chown", "fchown", "lchown", "fchownat", "utime", "utimes", "utimensat", "futimesat",
    "setxattr", "lsetxattr", "fsetxattr", "removexattr", "lremovexattr", "fremovexattr", "truncate",
    "shmget", "shmat", "shmctl", "semget", "semop", "semctl", "semtimedop", "msgget", "msgsnd",
    "msgrcv", "msgctl", "mq_open", "mq_unlink", "mq_timedsend", "mq_notify", "io_uring_setup",
    "io_uring_enter", "io_uring_register", "unshare", "setns", "keyctl", "add_key", "request_key",
    "bpf", "perf_event_open", "mount", "umount2", "pivot_root", "chroot", "open_tree", "move_mount",
    "fsopen", "fsconfig", "fsmount", "fspick", "mount_setattr", "reboot", "init_module",
    "finit_module", "delete_module", "kexec_load", "kexec_file_load", "settimeofday",
    "clock_settime", "clock_adjtime", "adjtimex", "swapon", "swapoff", "acct", "sethostname",
    "setdomainname", "quotactl", "pidfd_getfd", "process_madvise", "process_mrelease",
    "migrate_pages", "vhangup", "open_by_handle_at", "fanotify_init", "fanotify_mark", "iopl",
    "ioperm",
    # nothing leaves the command's process group, so Gary can stop all of it when it ends
    "setsid", "setpgid",
)
# signals that do nothing to a process that does not ask for them: (call, argument of the signal)
SIGNAL_CALLS = (
    ("kill", 1), ("tkill", 1), ("tgkill", 2), ("rt_sigqueueinfo", 1), ("rt_tgsigqueueinfo", 2),
    ("pidfd_send_signal", 1),
)
# fmt: on
HARMLESS_SIGNALS = (0, 17, 23, 28)  # a probe, SIGCHLD, SIGURG, SIGWINCH (x86_64 and arm64)
# only on the process itself (argument 0, or 1 for setpriority and ioprio_set, is 0)
# fmt: off
SELF_ONLY = (
    ("setpriority", 1), ("ioprio_set", 1), ("sched_setparam", 0), ("sched_setscheduler", 0),
    ("sched_setaffinity", 0), ("sched_setattr", 0), ("prlimit64", 0), ("move_pages", 0),
)
# fmt: on
AF_NETLINK = 16
NAMESPACE_FLAGS = 0x7E020000  # CLONE_NEWNS, NEWCGROUP, NEWUTS, NEWIPC, NEWUSER, NEWPID, NEWNET
FCNTL_REFUSED = (8, 10, 15, 1024)  # F_SETOWN, F_SETSIG, F_SETOWN_EX, F_SETLEASE
IOCTL_REFUSED = (0x8901, 0x8902, 0x5412)  # FIOSETOWN, SIOCSPGRP, TIOCSTI
LOCK_EX = 2


def _arg(index):
    return 16 + 8 * index  # the low 32 bits of args[index] in struct seccomp_data


def reading_filter(machine):
    """The seccomp program for a command that may only read, as (code, jt, jf, k) tuples, or
    None on a CPU this has no table for."""
    numbers = SYSCALLS.get(machine)
    if numbers is None:
        return None
    deny = (RET_K, 0, 0, RET_ERRNO | EPERM)
    allow = (RET_K, 0, 0, RET_ALLOW)
    out = [
        (LD_W_ABS, 0, 0, 4),  # arch
        (JEQ_K, 1, 0, AUDIT_ARCH[machine]),
        deny,
        (LD_W_ABS, 0, 0, 0),  # nr
    ]
    if machine == "x86_64":
        out += [(JSET_K, 0, 1, X32_BIT), deny]

    def when(name, body):
        """``body`` runs for the call ``name`` (it must end in a return); others skip it."""
        out.append((JEQ_K, 0, len(body), numbers[name]))
        out.extend(body)

    for name in REFUSED_CALLS:
        if name in numbers:
            out += [(JEQ_K, 0, 1, numbers[name]), deny]
    when("clone3", [(RET_K, 0, 0, RET_ERRNO | ENOSYS)])
    when("clone", [(LD_W_ABS, 0, 0, _arg(0)), (JSET_K, 0, 1, NAMESPACE_FLAGS), deny, allow])
    when("socket", [(LD_W_ABS, 0, 0, _arg(0)), (JEQ_K, 0, 1, AF_NETLINK), allow, deny])
    for name, index in SIGNAL_CALLS:
        checks = [(LD_W_ABS, 0, 0, _arg(index))]
        for position, signal in enumerate(HARMLESS_SIGNALS):
            checks.append((JEQ_K, len(HARMLESS_SIGNALS) - position, 0, signal))
        when(name, [*checks, deny, allow])
    for name, index in SELF_ONLY:
        when(name, [(LD_W_ABS, 0, 0, _arg(index)), (JEQ_K, 0, 1, 0), allow, deny])
    for name, values in (("fcntl", FCNTL_REFUSED), ("ioctl", IOCTL_REFUSED)):
        checks = [(LD_W_ABS, 0, 0, _arg(1))]
        for position, value in enumerate(values):
            checks.append((JEQ_K, len(values) - position, 0, value))
        when(name, [*checks, allow, deny])
    when("flock", [(LD_W_ABS, 0, 0, _arg(1)), (JSET_K, 0, 1, LOCK_EX), deny, allow])
    out.append(allow)
    return out


class SockFilter(ctypes.Structure):
    _fields_ = [
        ("code", ctypes.c_uint16),
        ("jt", ctypes.c_uint8),
        ("jf", ctypes.c_uint8),
        ("k", ctypes.c_uint32),
    ]


class SockFprog(ctypes.Structure):
    _fields_ = [("len", ctypes.c_uint16), ("filter", ctypes.POINTER(SockFilter))]


class CapHeader(ctypes.Structure):
    _fields_ = [("version", ctypes.c_uint32), ("pid", ctypes.c_int)]


class CapData(ctypes.Structure):
    _fields_ = [
        ("effective", ctypes.c_uint32),
        ("permitted", ctypes.c_uint32),
        ("inheritable", ctypes.c_uint32),
    ]


def drop_capabilities(libc):
    """No capability left, and none to get back: the bounding set is emptied too."""
    PR_CAPBSET_DROP = 24
    for cap in range(64):
        libc.prctl(PR_CAPBSET_DROP, cap, 0, 0, 0)  # EINVAL past the last one: fine
    header = CapHeader(0x20080522, 0)
    data = (CapData * 2)()
    if libc.capset(ctypes.byref(header), data) != 0:
        fail(f"capset failed (errno {ctypes.get_errno()})")


def install_filter(libc, program):
    array = (SockFilter * len(program))(*(SockFilter(*item) for item in program))
    prog = SockFprog(len(program), array)
    if libc.prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, ctypes.byref(prog), 0, 0) != 0:
        fail(f"seccomp failed (errno {ctypes.get_errno()})")


def all_rights(abi):
    rights = (1 << 13) - 1
    if abi >= 2:
        rights |= REFER
    if abi >= 3:
        rights |= TRUNCATE
    if abi >= 5:
        rights |= IOCTL_DEV
    return rights


class RulesetAttr(ctypes.Structure):
    _fields_ = [("handled_access_fs", ctypes.c_uint64)]


class RulesetAttrNet(ctypes.Structure):  # ABI 4: TCP too
    _fields_ = [("handled_access_fs", ctypes.c_uint64), ("handled_access_net", ctypes.c_uint64)]


class PathBeneathAttr(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("allowed_access", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]


def fail(message):
    sys.stderr.write(f"gary sandbox: {message}. The command was not run.\n")
    sys.stderr.flush()
    os._exit(126)


def main(argv):
    if len(argv) < 3:
        fail("usage: launcher.py SPEC PROGRAM [ARGS...]")
    if platform.system() != "Linux":
        fail("Landlock needs Linux")
    spec = json.loads(argv[1])
    program = argv[2:]
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long

    abi = libc.syscall(
        SYS_CREATE_RULESET, None, ctypes.c_size_t(0), ctypes.c_uint32(CREATE_RULESET_VERSION)
    )
    if abi < 1:
        fail("Landlock is not available in this kernel")
    handled = all_rights(abi)
    reading = bool(spec.get("reading"))
    seccomp = None
    if reading:
        seccomp = reading_filter(platform.machine())
        if seccomp is None:
            fail(f"a read-only command needs x86_64 or aarch64, not {platform.machine()}")
    if reading and abi >= 4:
        attr = RulesetAttrNet(handled, NET_BIND_TCP | NET_CONNECT_TCP)  # no rule: no TCP at all
    else:
        attr = RulesetAttr(handled)
    ruleset = libc.syscall(
        SYS_CREATE_RULESET,
        ctypes.byref(attr),
        ctypes.c_size_t(ctypes.sizeof(attr)),
        ctypes.c_uint32(0),
    )
    if ruleset < 0:
        fail(f"landlock_create_ruleset failed (errno {ctypes.get_errno()})")

    protect = {os.path.normpath(p) for p in spec.get("protect", [])}
    readonly = {os.path.normpath(p) for p in spec.get("readonly", [])} - protect
    special = protect | readonly

    def add(path, rights):
        try:
            fd = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
        except OSError:
            return  # gone since it was listed, or unreadable: no rule, so no access
        try:
            st = os.fstat(fd)
            import stat as _stat

            if not _stat.S_ISDIR(st.st_mode):
                rights &= FILE_RIGHTS
            if _stat.S_ISLNK(st.st_mode):
                return  # a symlink: access is decided at its target's real place
            rule = PathBeneathAttr(rights & handled, fd)
            if (
                libc.syscall(
                    SYS_ADD_RULE,
                    ctypes.c_int(ruleset),
                    ctypes.c_int(RULE_PATH_BENEATH),
                    ctypes.byref(rule),
                    ctypes.c_uint32(0),
                )
                < 0
            ):
                fail(f"landlock_add_rule failed for {path} (errno {ctypes.get_errno()})")
        finally:
            os.close(fd)

    def is_ancestor(path):
        prefix = path.rstrip("/") + "/"
        return any(p.startswith(prefix) for p in special)

    def walk(directory):
        add(directory, READ_DIR)  # list it, nothing more
        try:
            names = os.listdir(directory)
        except OSError:
            return
        for name in names:
            full = os.path.join(directory, name)
            if full in protect:
                continue
            if full in readonly:
                add(full, READ_FILE | READ_DIR)
                continue
            if is_ancestor(full) and os.path.isdir(full) and not os.path.islink(full):
                walk(full)
            else:
                add(full, granted)

    granted = READS if reading else handled
    if special:
        walk("/")
    else:
        add("/", granted)
    if reading:
        add("/dev/null", READ_FILE | WRITE_FILE)
        scratch = spec.get("scratch")
        if scratch:
            add(os.path.normpath(scratch), handled)

    if libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        fail("prctl(NO_NEW_PRIVS) failed")
    if reading:
        drop_capabilities(libc)
    if libc.syscall(SYS_RESTRICT_SELF, ctypes.c_int(ruleset), ctypes.c_uint32(0)) < 0:
        fail(f"landlock_restrict_self failed (errno {ctypes.get_errno()})")
    os.close(ruleset)
    if seccomp is not None:
        install_filter(libc, seccomp)
    try:
        os.execvp(program[0], program)
    except OSError as exc:
        fail(f"could not start {program[0]}: {exc}")


if __name__ == "__main__":
    main(sys.argv)
