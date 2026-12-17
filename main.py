"""Shortest path through grid mazes, tuned for CPU time.

Two searches share the work, picked per maze:

* Open, low-wall mazes go to a bitset BFS.  The whole frontier is one
  Python integer, so a level is a handful of big-int shifts and ANDs
  done in C.  That wins when the frontier is wide, and loses badly
  when the path is long and winding, so the attempt is capped: too
  many levels, or a frontier that stays narrow, and we abandon it.
* Everything else gets a bidirectional BFS over a padded byte grid,
  always expanding the smaller frontier a whole level at a time.
  Expanding whole levels is what makes the meeting test exact: the
  first time one side generates a cell the other side owns, the
  answer is the two frontier depths plus one.  If both frontiers
  stay tiny for a long while the maze is really a corridor, and we
  stop paying the two-sided bookkeeping and just walk from S; the
  same depth arithmetic still gives the exact answer when that walk
  reaches a cell the E side had already claimed.
"""

import os

# Bytes that are open cells become '1', everything else '0'; the
# newline separator is left alone so rows can be split afterwards.
_BITS = bytes(
    10 if c == 10 else 49 if c in (46, 83, 69) else 48 for c in range(256)
)


def _bitset(chunk, width):
    """Level-by-level BFS with the frontier packed into an int.

    Rows are padded to a whole number of bytes, so the padding bits
    (always zero in the open mask) act as the wall that stops a move
    wrapping from the end of one row to the start of the next.
    Returns None when the maze turns out to suit the cell search
    better, so the caller can fall back.
    """
    row_bits = (width + 8) // 8 * 8
    row_bytes = row_bits // 8
    rows = chunk.translate(_BITS).split(b"\n")
    open_mask = int.from_bytes(
        b"".join(
            int(row[::-1], 2).to_bytes(row_bytes, "little") for row in rows
        ),
        "little",
    )
    stride = width + 1
    s_pos = chunk.find(83)
    e_pos = chunk.find(69)
    start = (s_pos // stride) * row_bits + s_pos % stride
    goal = 1 << ((e_pos // stride) * row_bits + e_pos % stride)
    frontier = 1 << start
    unvisited = open_mask ^ frontier
    depth = 0
    size = len(chunk)
    while frontier:
        frontier = (
            (frontier << 1)
            | (frontier >> 1)
            | (frontier << row_bits)
            | (frontier >> row_bits)
        ) & unvisited
        depth += 1
        if frontier & goal:
            return depth
        if depth >= 1400:
            return None
        # A frontier that is still a thread early on means a
        # corridor: each level costs a pass over the whole grid's
        # bits to move a handful of cells.  Hand it over.  Only
        # early, though -- a frontier also narrows near the goal,
        # and abandoning the search there would waste it all.
        if 64 <= depth <= 256 and depth & 31 == 0:
            if frontier.bit_count() * 8000 < size:
                return None
        unvisited ^= frontier
    return -1


def _cells(chunk, width):
    """Bidirectional BFS on a byte grid padded with a wall border.

    The chunk keeps its newlines: with stride = width + 1 the
    newline column sits between the last cell of a row and the first
    cell of the next, and the zero padding above and below closes
    the grid, so no neighbour index ever needs a bounds check.
    Visited cells are overwritten in place, 1 from S and 2 from E;
    only '.' (46) can still be claimed.
    """
    stride = width + 1
    grid = bytearray(stride + len(chunk) + 1 + stride)
    grid[stride : stride + len(chunk)] = chunk
    start = chunk.find(83) + stride
    goal = chunk.find(69) + stride
    grid[start] = 1
    grid[goal] = 2
    front_s = [start]
    front_e = [goal]
    depth_s = 0
    depth_e = 0
    while front_s and front_e:
        size_s = len(front_s)
        size_e = len(front_e)
        if size_s < 4 and size_e < 4 and depth_s >= 96 <= depth_e:
            break
        # Smaller frontier first; on a tie take the shallower side
        # so a corridor is explored from both ends.  Neither side
        # may run more than 64 levels ahead of the other, or a
        # small enclosed pocket around the lagging endpoint would
        # never get the chance to exhaust itself and end the search.
        if depth_s - depth_e > 64:
            front, marker, other = front_e, 2, 1
        elif depth_e - depth_s > 64:
            front, marker, other = front_s, 1, 2
        elif size_s < size_e or (size_s == size_e and depth_s <= depth_e):
            front, marker, other = front_s, 1, 2
        else:
            front, marker, other = front_e, 2, 1
        nxt = []
        append = nxt.append
        for pos in front:
            near = pos - 1
            cell = grid[near]
            if cell == 46:
                grid[near] = marker
                append(near)
            elif cell == other:
                return depth_s + depth_e + 1
            near = pos + 1
            cell = grid[near]
            if cell == 46:
                grid[near] = marker
                append(near)
            elif cell == other:
                return depth_s + depth_e + 1
            near = pos - stride
            cell = grid[near]
            if cell == 46:
                grid[near] = marker
                append(near)
            elif cell == other:
                return depth_s + depth_e + 1
            near = pos + stride
            cell = grid[near]
            if cell == 46:
                grid[near] = marker
                append(near)
            elif cell == other:
                return depth_s + depth_e + 1
        if marker == 1:
            front_s = nxt
            depth_s += 1
        else:
            front_e = nxt
            depth_e += 1
    else:
        return -1
    # Corridor: finish from the S side alone.  The E side's claimed
    # cells are all within depth_e of E, and no meeting happened
    # while both balls grew, so the first claimed cell this walk
    # touches closes a shortest path of depth + depth_e + 1.
    front = front_s
    depth = depth_s
    while front:
        if len(front) == 1:
            # A single-cell frontier in a corridor needs no level
            # lists at all: just walk the forced path until it
            # branches, ends, or touches the E side's ground.
            pos = front[0]
            while True:
                first = -1
                second = -1
                near = pos - 1
                cell = grid[near]
                if cell == 46:
                    first = near
                elif cell == 2:
                    return depth + depth_e + 1
                near = pos + 1
                cell = grid[near]
                if cell == 46:
                    if first < 0:
                        first = near
                    else:
                        second = near
                elif cell == 2:
                    return depth + depth_e + 1
                near = pos - stride
                cell = grid[near]
                if cell == 46:
                    if first < 0:
                        first = near
                    elif second < 0:
                        second = near
                elif cell == 2:
                    return depth + depth_e + 1
                near = pos + stride
                cell = grid[near]
                if cell == 46:
                    if first < 0:
                        first = near
                    elif second < 0:
                        second = near
                elif cell == 2:
                    return depth + depth_e + 1
                if second >= 0:
                    front = []
                    for near in (pos - 1, pos + 1, pos - stride, pos + stride):
                        if grid[near] == 46:
                            grid[near] = 1
                            front.append(near)
                    depth += 1
                    break
                if first < 0:
                    return -1
                grid[first] = 1
                pos = first
                depth += 1
            continue
        nxt = []
        append = nxt.append
        for pos in front:
            near = pos - 1
            cell = grid[near]
            if cell == 46:
                grid[near] = 1
                append(near)
            elif cell == 2:
                return depth + depth_e + 1
            near = pos + 1
            cell = grid[near]
            if cell == 46:
                grid[near] = 1
                append(near)
            elif cell == 2:
                return depth + depth_e + 1
            near = pos - stride
            cell = grid[near]
            if cell == 46:
                grid[near] = 1
                append(near)
            elif cell == 2:
                return depth + depth_e + 1
            near = pos + stride
            cell = grid[near]
            if cell == 46:
                grid[near] = 1
                append(near)
            elif cell == 2:
                return depth + depth_e + 1
        front = nxt
        depth += 1
    return -1


def solve(chunk):
    width = chunk.find(b"\n")
    if width < 0:
        width = len(chunk)
    stride = width + 1
    s_pos = chunk.find(83)
    e_pos = chunk.find(69)
    manhattan = abs(s_pos // stride - e_pos // stride) + abs(
        s_pos % stride - e_pos % stride
    )
    if manhattan == 1:
        return 1
    # The bitset search pays per level, so it only gets mazes whose
    # shortest path cannot already be long (Manhattan is a floor)
    # and whose walls are sparse enough that the path is unlikely
    # to twist far past that floor.  The cap inside _bitset is the
    # safety net when the guess is wrong.
    if (
        len(chunk) >= 3000
        and manhattan <= 1150
        and chunk.count(35) * 50 <= len(chunk) * 19
    ):
        answer = _bitset(chunk, width)
        if answer is not None:
            return answer
    return _cells(chunk, width)


def main():
    name = next(entry for entry in os.listdir("/input") if entry.endswith(".in"))
    with open("/input/" + name, "rb") as handle:
        data = handle.read()
    if data.endswith(b"\n"):
        data = data[:-1]
    answers = [str(solve(chunk)) for chunk in data.split(b"\n\n")]
    os.makedirs("/output", exist_ok=True)
    with open("/output/" + name[:-3] + ".out", "w") as handle:
        handle.write("\n".join(answers) + "\n")


main()
