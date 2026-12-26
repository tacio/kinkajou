#!/usr/bin/env python3
"""Output files appear complete or not at all, whatever happens to kj on the way.

A limit on the size of files stops it at an exact byte: either the system kills it there, or, if
it ignores that signal, refuses to write more, like a full disk. Then come kills at random
moments, readers and writers that get in each other's way, and what cannot be replaced.

    tests/save_test.py path/to/kj [--seed S]
"""
import argparse, concurrent.futures, os, random, resource, signal, stat, subprocess, sys, tempfile, threading, time

OLD = b"what was there before\n"
GEO = " | with g = point(x, id / 1000)"
FORMATS = ["csv", "json", "arrow", "arrows", "parquet", "geojson", "geojsonl"]
checks = 0


def check(ok, what):
    global checks
    checks += 1
    if not ok:
        raise SystemExit(f"FAIL {what}")


def read(path):
    with open(path, "rb") as f:
        return f.read()


def write(path, data):
    with open(path, "wb") as f:
        f.write(data)


def drafts(folder):
    return [os.path.join(folder, n) for n in os.listdir(folder) if n.startswith(".kj-")]


def run(cmd, size=None, killed=True, **kw):
    """Run a command that may write files of `size` bytes. One more kills it, or is refused."""
    def limit():
        # With 1, unlike 0, the system does not even start the program that collects core dumps.
        resource.setrlimit(resource.RLIMIT_CORE, (1, 1))
        resource.setrlimit(resource.RLIMIT_FSIZE, (size, size))
        signal.signal(signal.SIGXFSZ, signal.SIG_DFL if killed else signal.SIG_IGN)
    return subprocess.run(cmd, capture_output=True, timeout=60, preexec_fn=limit if size is not None else None, **kw)


def stopped_at_every_stage(kj, dir, src, ext):
    path = os.path.join(dir, "out." + ext)
    cmd = [kj, src + GEO, "-o", path]
    check(run(cmd).returncode == 0, f"{ext}: cannot be written")
    new = read(path)
    n = len(new)
    for size in sorted({0, 1, 100, n - 1, n, *(random.randrange(n) for _ in range(6))}):
        for killed in (True, False):
            for old in (OLD, None):
                what = f"{ext}: {size} of {n} bytes, {'killed' if killed else 'refused'}, {'with' if old else 'without'} an old file"
                if old:
                    write(path, old)
                elif os.path.exists(path):
                    os.remove(path)
                r = run(cmd, size, killed)
                if size == n:
                    check(r.returncode == 0 and read(path) == new, what)
                else:
                    check(r.returncode == (-signal.SIGXFSZ if killed else 1), f"{what}: exit {r.returncode}")
                    check(killed or b"failed: the file is too large" in r.stderr, f"{what}: {r.stderr}")
                    check(read(path) == old if old else not os.path.exists(path), what)
                check(not drafts(dir), f"{what}: left {drafts(dir)}")


def killed_at_any_moment(kj, dir, src):
    path = os.path.join(dir, "out.csv")
    cmd = [kj, src + GEO, "-o", path]
    took = []
    for _ in range(5):
        t = time.monotonic()
        check(run(cmd).returncode == 0, "cannot be written")
        took.append(time.monotonic() - t)
    new = read(path)
    done = 0
    for _ in range(60):
        write(path, OLD)
        p = subprocess.Popen(cmd, stderr=subprocess.DEVNULL)
        time.sleep(random.uniform(0, 1.3 * sorted(took)[2]))
        p.kill()
        p.wait()
        got = read(path)
        check(got in (OLD, new), f"killed: {len(got)} of {len(new)} bytes")
        done += got == new
        # It has a name of its own for an instant, but only when it is complete.
        for d in drafts(dir):
            check(read(d) == new, "killed: left an incomplete draft")
            os.remove(d)
    return f"{done} of 60 kills came too late"


def others_at_the_same_time(kj, dir, src):
    path = os.path.join(dir, "out.csv")
    cmds = [[kj, f"{src} | head {n}", "-o", path] for n in (5000, 9000, 20000)]
    whole = []
    for c in cmds:
        check(run(c).returncode == 0, "cannot be written")
        whole.append(read(path))
    stop, seen, bad = threading.Event(), set(), []

    def reader():
        while not stop.is_set():
            b = read(path)
            seen.add(whole.index(b)) if b in whole else bad.append(len(b))
    t = threading.Thread(target=reader)
    t.start()
    try:
        for _ in range(12):
            ps = [subprocess.Popen(c) for c in cmds]
            for p in ps:
                check(p.wait() == 0, "writers at the same time: one failed")
    finally:
        stop.set()
        t.join()
    check(not bad, f"a reader saw a file of {bad[:3]} bytes")
    check(len(seen) > 1, "the reader saw no change")
    check(not drafts(dir), "writers at the same time: left a draft")


def what_a_file_keeps(kj, dir, src):
    path, link = os.path.join(dir, "real.csv"), os.path.join(dir, "link.csv")
    query = f"{src} | head 3"
    want = run([kj, query, "--csv"]).stdout
    write(path, OLD)
    os.symlink("real.csv", link)
    for mode in (0o600, 0o640, 0o666, 0o755):
        os.chmod(path, mode)
        check(run([kj, query, "-o", link]).returncode == 0 and read(path) == want, "through a link")
        check(os.path.islink(link), "the link was replaced")
        check(stat.S_IMODE(os.stat(path).st_mode) == mode, f"mode {mode:o} was lost")
    check(run([kj, query, "-o", link], 5).returncode != 0 and read(path) == want, "killed, through a link")
    # Reading and writing the same file.
    check(run([kj, f"{path} | head 2", "-o", path]).returncode == 0, "in place")
    check(read(path) == b"".join(want.splitlines(True)[:3]), "in place")
    # A bare name, in the current folder.
    check(run([kj, query, "-o", "bare.csv"], cwd=dir).returncode == 0 and read(os.path.join(dir, "bare.csv")) == want, "a bare name")
    if os.geteuid() != 0:
        write(path, OLD)
        os.chmod(path, 0o444)
        r = run([kj, query, "-o", path])
        check(r.returncode == 1 and b"permission denied" in r.stderr and read(path) == OLD, "a protected file")
        os.chmod(path, 0o644)
        os.chmod(dir, 0o555)
        r = run([kj, query, "-o", path])
        os.chmod(dir, 0o755)
        check(r.returncode == 1 and b"its folder takes no new file" in r.stderr and read(path) == OLD, "a protected folder")
    check(not drafts(dir), "left a draft")


def what_cannot_be_replaced(kj, dir, src):
    query = f"{src} | head 3000"
    want = run([kj, query, "--csv"]).stdout
    fifo = os.path.join(dir, "fifo")
    os.mkfifo(fifo)
    p = subprocess.Popen([kj, query, "-o", fifo])
    check(read(fifo) == want and p.wait() == 0, "a named pipe")
    check(stat.S_ISFIFO(os.stat(fifo).st_mode), "the named pipe was replaced")
    r, w = os.pipe()
    p = subprocess.Popen([kj, query, "-o", f"/dev/fd/{w}"], pass_fds=[w])
    os.close(w)
    with os.fdopen(r, "rb") as f:
        check(f.read() == want and p.wait() == 0, "/dev/fd")
    check(run([kj, query, "-o", "/dev/stdout"]).stdout == want, "/dev/stdout, a pipe")
    path = os.path.join(dir, "stdout")
    with open(path, "wb") as f:
        node = os.fstat(f.fileno()).st_ino
        check(subprocess.run([kj, query, "-o", "/dev/stdout"], stdout=f).returncode == 0, "/dev/stdout, a file")
    check(read(path) == want and os.stat(path).st_ino == node, "/dev/stdout, a file")
    r = run([kj, query, "-o", "/dev/full"])
    check(r.returncode == 1 and b"failed" in r.stderr, "/dev/full")


def without_proc(kj, dir, src):
    """Without /proc a draft needs a name from the start, as on a file system that knows no other."""
    no = "not run without /proc, which needs user namespaces"
    hide = ["unshare", "-rm", "sh", "-c", 'mount -t tmpfs none /proc && exec "$@"', "sh"]
    try:
        if run([*hide, "true"]).returncode != 0:
            return no
    except FileNotFoundError:
        return no
    path = os.path.join(dir, "out.parquet")
    cmd = [*hide, kj, src + GEO, "-o", path]
    check(run(cmd).returncode == 0, "without /proc: cannot be written")
    new = read(path)
    for size in (0, 1, len(new) // 2, len(new) - 1, len(new)):
        for killed in (True, False):
            write(path, OLD)
            r = run(cmd, size, killed)
            what = f"without /proc: {size} of {len(new)} bytes, {'killed' if killed else 'refused'}"
            check((r.returncode == 0) == (size == len(new)), f"{what}: exit {r.returncode}")
            check(read(path) == (new if size == len(new) else OLD), what)
            # Only a kill leaves something behind here.
            check(len(drafts(dir)) == (killed and size < len(new)), f"{what}: left {drafts(dir)}")
            for d in drafts(dir):
                os.remove(d)


def part(seed, fn, *args):
    """In a process of its own: how many checks it made, and what else there is to say."""
    global checks
    checks = 0
    random.seed(seed)
    note = fn(*args)
    return checks, note


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("kj")
    ap.add_argument("--seed", type=int, default=random.randrange(10**9))
    a = ap.parse_args()
    print(f"seed {a.seed}")
    kj = os.path.abspath(a.kj)
    parts = [(stopped_at_every_stage, ext) for ext in FORMATS]
    parts += [(f,) for f in (killed_at_any_moment, others_at_the_same_time, what_a_file_keeps, what_cannot_be_replaced, without_proc)]
    with tempfile.TemporaryDirectory(prefix="kinkajou-save-") as top:
        src = os.path.join(top, "in.csv")
        with open(src, "w") as f:
            f.write("id,name,x\n")
            f.writelines(f"{i},name {i * 7919 % 10007},{i * 31 % 1000}.{i % 10}\n" for i in range(20000))
        with concurrent.futures.ProcessPoolExecutor(4) as pool:
            jobs = []
            for i, (fn, *args) in enumerate(parts):
                dir = os.path.join(top, str(i))
                os.mkdir(dir)
                jobs.append(pool.submit(part, a.seed + i, fn, kj, dir, src, *args))
            try:
                done = [j.result() for j in jobs]
            except SystemExit as e:
                pool.shutdown(cancel_futures=True)
                print(e)
                return 1
    print("; ".join([f"ok: {sum(n for n, _ in done)} checks", *(note for _, note in done if note)]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
