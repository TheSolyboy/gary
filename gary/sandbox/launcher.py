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
                add(full, handled)

    if special:
        walk("/")
    else:
        add("/", handled)

    if libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        fail("prctl(NO_NEW_PRIVS) failed")
    if libc.syscall(SYS_RESTRICT_SELF, ctypes.c_int(ruleset), ctypes.c_uint32(0)) < 0:
        fail(f"landlock_restrict_self failed (errno {ctypes.get_errno()})")
    os.close(ruleset)
    try:
        os.execvp(program[0], program)
    except OSError as exc:
        fail(f"could not start {program[0]}: {exc}")


if __name__ == "__main__":
    main(sys.argv)
