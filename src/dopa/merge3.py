"""Line-based 3-way merge in pure Python, for places without `git merge-file` (the Android app).

Output and exit code follow `git merge-file -p --diff3 -L ours -L base -L theirs`: conflicts are written
as <<<<<<< ours / ||||||| base / ======= / >>>>>>> theirs blocks, and the count of conflicts is returned.
"""
from difflib import SequenceMatcher


def _sync_points(base: list[str], a: list[str], b: list[str]) -> list[tuple[int, int, int, int]]:
    """(base_i, a_i, b_i, length) runs where all three agree, plus a zero-length end marker."""
    ma = {i: j for bi, aj, n in SequenceMatcher(None, base, a, autojunk=False).get_matching_blocks() for i, j in
          zip(range(bi, bi + n), range(aj, aj + n))}
    mb = {i: j for bi, bj, n in SequenceMatcher(None, base, b, autojunk=False).get_matching_blocks() for i, j in
          zip(range(bi, bi + n), range(bj, bj + n))}
    out, i = [], 0
    while i < len(base):
        if i in ma and i in mb:
            s, ai, bi = i, ma[i], mb[i]
            n = 0
            while i < len(base) and i in ma and i in mb and ma[i] == ai + n and mb[i] == bi + n:
                i += 1
                n += 1
            out.append((s, ai, bi, n))
        else:
            i += 1
    out.append((len(base), len(a), len(b), 0))
    return out


def merge(base: str, a: str, b: str) -> tuple[str, int]:
    """(merged text, number of conflicts). Changes on one side win; the same change on both sides is taken once."""
    O, A, B = base.splitlines(keepends=True), a.splitlines(keepends=True), b.splitlines(keepends=True)
    out, conflicts = [], 0
    oi = ai = bi = 0
    for so, sa, sb, n in _sync_points(O, A, B):
        o_ch, a_ch, b_ch = O[oi:so], A[ai:sa], B[bi:sb]
        if a_ch == o_ch:
            out += b_ch
        elif b_ch == o_ch or a_ch == b_ch:
            out += a_ch
        else:
            conflicts += 1
            out += ["<<<<<<< ours\n", *_nl(a_ch), "||||||| base\n", *_nl(o_ch), "=======\n", *_nl(b_ch), ">>>>>>> theirs\n"]
        out += O[so:so + n]
        oi, ai, bi = so + n, sa + n, sb + n
    return "".join(out), conflicts


def _nl(lines: list[str]) -> list[str]:
    """Inside a conflict block every line must end with a newline, or the marker after it would join it."""
    return [*lines[:-1], lines[-1] if lines[-1].endswith("\n") else lines[-1] + "\n"] if lines else []
