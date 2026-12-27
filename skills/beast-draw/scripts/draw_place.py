"""Puts boxes on a grid, leads lines around them and finds a free place for every label. The same input gives the same picture.

The grid counts in half steps: boxes stand two steps apart, so a box can also stand in the middle between two others.
Between the centre lines of the boxes run free lines. A connection is led along these lines only, so it cannot cross a box.
Connections that use the same line are then moved apart.
"""
import heapq
import math

STEP = 14                              # between two parallel lines
PAD, HEAD = 18, 34                     # room inside a frame, and at its top, where its name stands
TURN, CROSS = 45, 90                   # what a bend and a crossing cost, as pixels of detour
SIDES = ((1, 0), (0, 1), (-1, 0), (0, -1))   # right, down, left, up
NOTCH, DISH = 20, 7                    # depth of the points of a hexagon, height of the lid of a database


class Plan:
    """The finished layout: places of boxes, lines, labels and frames, and how good it is."""


# ---------- where the boxes stand ----------

def forward(units, links):
    """The links without those that close a circle, looked at in the order of the text."""
    out = {u: [] for u in units}
    for u, v in links:
        if u != v and v not in out[u]:
            out[u].append(v)
    entered = {v for u in units for v in out[u]}
    state, keep = {}, []
    for start in sorted(units, key=lambda u: u in entered):
        if start in state:
            continue
        state[start], stack = 1, [(start, iter(out[start]))]
        while stack:
            u, rest = stack[-1]
            v = next(rest, None)
            if v is None:
                state[u] = 2
                stack.pop()
            elif state.get(v) != 1:
                keep.append((u, v))
                if v not in state:
                    state[v] = 1
                    stack.append((v, iter(out[v])))
    return keep


def arrange(units, links, size, right, half, flip):
    """First places for the units of one container. `size` is in half steps. Returns {unit: (x, y)} of the upper left corner."""
    links = forward(units, links)
    before, after = {u: [] for u in units}, {u: [] for u in units}
    for u, v in links:
        before[v].append(u)
        after[u].append(v)
    main = 0 if right else 1
    start, left, order = {u: 0 for u in units}, {u: len(before[u]) for u in units}, [u for u in units if not before[u]]
    for u in order:
        for v in after[u]:
            start[v] = max(start[v], start[u] + size[u][main])
            left[v] -= 1
            if not left[v]:
                order.append(v)
    for u in reversed(order):
        if after[u] and len(after[u]) > len(before[u]):
            start[u] = max(start[u], min(start[v] for v in after[u]) - size[u][main])
    across, done = {}, []
    for u in sorted(reversed(units) if flip else units, key=lambda u: start[u]):
        near = [across[v] + size[v][1 - main] / 2 for v in before[u] + after[u] if v in across]
        wish = round(sum(near) / len(near) - size[u][1 - main] / 2) if near else 0
        others = [v for v in done if start[v] < start[u] + size[u][main] and start[u] < start[v] + size[v][main]]
        free = lambda at: all(at + size[u][1 - main] <= across[v] or at >= across[v] + size[v][1 - main] for v in others)
        wish += 0 if half else wish % 2
        across[u] = next(at for n in range(0, 200 * len(units), 1 if half else 2) for at in (wish + n, wish - n) if free(at))
        done.append(u)
    return {u: (start[u], across[u]) if right else (across[u], start[u]) for u in units}


class Scene:
    """The boxes with their groups. Groups are numbered; `parent` tells for each box and group in which group it stands (None: in none)."""

    def __init__(self, boxes, links, parent, shapes, flow):
        self.boxes, self.links, self.parent, self.shapes, self.flow = boxes, links, parent, shapes, flow
        self.units = {}
        for u in list(boxes) + [g for g in parent if isinstance(g, int)]:
            self.units.setdefault(parent.get(u), []).append(u)
        self.inside = {}
        for c in self.units:
            self.inside[c] = [b for b in boxes if c in self.chain(b)]
        self.pos = {}
        self.meet = [self.shared(a, b) for a, b in links]
        self.rivals = [[(m, c, d) for m, (c, d) in enumerate(links) if len({a, b, c, d}) == 4] for a, b in links]

    def chain(self, u):
        """The containers of a unit, from the closest to the whole picture."""
        out = []
        while u is not None:
            u = self.parent.get(u)
            out.append(u)
        return out

    def shared(self, a, b):
        """The smallest container that holds both, and the units of it in which they stand."""
        ca, cb = [a] + self.chain(a), [b] + self.chain(b)
        c = next(x for x in ca[1:] if x in cb[1:])
        return c, ca[ca.index(c) - 1], cb[cb.index(c) - 1]

    def begin(self, right, turned, skip, half, flip):
        """First places. `right`: the whole reads from left to right. `turned`: groups that read the other way. `flip`: the last unit comes first."""
        self.right = {c: right != (c in turned) for c in self.units}
        size, at = {b: (2, 2) for b in self.boxes}, {}
        for c in sorted(self.units, key=lambda c: -len(self.chain(c)) if c is not None else 1):
            links = []
            for n, (s, ua, ub) in enumerate(self.meet):
                if s == c and ua != ub and n not in skip:
                    links.append((ua, ub))
            units = [u for u in self.units[c] if not isinstance(u, int) or self.inside.get(u)]
            at[c] = arrange(units, links, size, self.right[c], half, flip)
            x, y = min(p[0] for p in at[c].values()), min(p[1] for p in at[c].values())
            at[c] = {u: (p[0] - x, p[1] - y) for u, p in at[c].items()}
            size[c] = (max(p[0] + size[u][0] for u, p in at[c].items()), max(p[1] + size[u][1] for u, p in at[c].items()))
            if c is not None:
                size[c] = tuple(n + n % 2 for n in size[c])
        for b in self.boxes:
            x = y = 0
            for u, c in zip([b] + self.chain(b), self.chain(b)):
                x, y = x + at[c][u][0], y + at[c][u][1]
            self.pos[b] = (x, y)

    # ---------- a better place for each box ----------

    def area(self, u):
        if not isinstance(u, int):
            return *self.pos[u], self.pos[u][0] + 2, self.pos[u][1] + 2
        spots = [self.pos[b] for b in self.inside[u]]
        return min(x for x, _ in spots), min(y for _, y in spots), max(x for x, _ in spots) + 2, max(y for _, y in spots) + 2

    def valid(self, containers, moved):
        """Do the units that moved stand clear of the others in their container?"""
        for c in containers:
            areas = [(self.area(u), any(b in moved for b in self.inside[u]) if isinstance(u, int) else u in moved) for u in self.units[c] if not isinstance(u, int)
                     or self.inside.get(u)]
            for n, (a, new) in enumerate(areas):
                for b, other in areas[n + 1:]:
                    if (new or other) and a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                        return False
        return True

    def price(self, touched):
        """How good the places are, seen through the links in `touched`: short, straight, forward, without crossings."""
        total, (cx, cy), pos = 0.0, self.cell, self.pos
        for n in touched:
            a, b = self.links[n]
            if a == b:
                continue
            (x1, y1), (x2, y2) = pos[a], pos[b]
            dx, dy, sharp = (x2 - x1) * cx, (y2 - y1) * cy, self.shapes[a] in ("decision", "hexagon")
            along = dx if self.right[self.meet[n][0]] else dy
            total += .15 * (abs(dx) + abs(dy)) + (0 if not dx or not dy else 16 if sharp else 30)
            if n in self.both:
                total += 0 if along >= 0 else 20
            elif along <= 0:
                total += 25 if n in self.back else 200 if along < 0 else 0 if sharp else 80
            left, right, top, bottom = min(x1, x2), max(x1, x2), min(y1, y2), max(y1, y2)
            if not dx:
                total += 60 * sum(top <= y <= bottom and -2 < x - x1 < 2 for x, y in pos.values()) - 120
            elif not dy:
                total += 60 * sum(left <= x <= right and -2 < y - y1 < 2 for x, y in pos.values()) - 120
            for m, c, d in self.rivals[n]:
                if m > n or m not in touched:
                    (x3, y3), (x4, y4) = pos[c], pos[d]
                    if (x3 < right or x4 < right) and (x3 > left or x4 > left) and (y3 < bottom or y4 < bottom) and (y3 > top or y4 > top) and crossing(x1, y1, x2, y2,
                            x3, y3, x4, y4):
                        total += 45
        xs, ys = [p[0] for p in pos.values()], [p[1] for p in pos.values()]
        total += .02 * sum(xs if self.right[None] else ys)
        return total + .12 * ((max(xs) - min(xs)) * cx + (max(ys) - min(ys)) * cy)

    def levels(self, c, u, areas):
        """Where a unit may stand along the reading direction: right behind what leads to it, or beside a decision or a partner."""
        main, wide = (0, 2) if self.right[c] else (1, 3)
        mine, before, after, beside = areas[u], [], [], []
        for n, (s, ua, ub) in enumerate(self.meet):
            if s != c or ua == ub or u not in (ua, ub):
                continue
            other = areas[ub if u == ua else ua]
            if n in self.both or u == ub and self.shapes[self.links[n][0]] in ("decision", "hexagon"):
                beside.append(other[main])
            if n not in self.back and not (n in self.both and other[main] >= mine[main]):
                if u == ub and other[main] < mine[main] + 1:
                    before.append(other[wide])
                elif u == ua:
                    after.append(other[main] - (mine[wide] - mine[main]))
        return {max(before) if before else min(after) if after else mine[main], *beside}

    def improve(self, half, rounds=8):
        """Move single units, or exchange whole lanes, as long as that makes the picture better."""
        parts = lambda u: self.inside[u] if isinstance(u, int) else [u]
        for _ in range(rounds):
            before = dict(self.pos)
            for c in self.units:
                units = [u for u in self.units[c] if parts(u)]
                chain, along = [c] + (self.chain(c) if c is not None else []), 0 if self.right[c] else 1
                moved = lambda b, main, side: (self.pos[b][0] + main, self.pos[b][1] + side) if along == 0 else (self.pos[b][0] + side, self.pos[b][1] + main)
                for u in units + [None]:
                    areas, trials = {v: self.area(v) for v in units}, []
                    side = lambda v: areas[v][1 - along]
                    wide = lambda v: areas[v][3 - along] - side(v)
                    if u is None:
                        lanes = sorted({side(v) for v in units if wide(v) == 2})
                        for k, one in enumerate(lanes):
                            for two in lanes[k + 1:]:
                                trials.append({b: moved(b, 0, two - one if side(v) == one else one - two) for v in units if side(v) in (one, two) for b in parts(v)})
                    else:
                        for level in sorted(self.levels(c, u, areas)):
                            for step in range(-8, 9, 1 if half else 2):
                                trials.append({b: moved(b, level - areas[u][along], step) for b in parts(u)})
                        row = sorted((v for v in units if areas[v][along] == areas[u][along]), key=side)
                        for at in range(len(row)):       # the unit takes another place in its row, the ones between make room
                            order = [v for v in row if v != u]
                            order.insert(at, u)
                            places, edge = {}, side(row[0])
                            for v, slot in zip(order, row):
                                edge = max(edge, side(slot)) if wide(v) <= 2 else edge
                                places.update({b: moved(b, 0, edge - side(v)) for b in parts(v)})
                                edge += wide(v)
                            trials.append(places)
                    best = None
                    for places in trials:
                        places = {b: p for b, p in places.items() if p != self.pos[b]}
                        if not places:
                            continue
                        old, links = {b: self.pos[b] for b in places}, {n for n, (a, b) in enumerate(self.links) if a in places or b in places}
                        was = self.price(links)
                        self.pos.update(places)
                        if self.valid(chain, places):
                            gain = was - self.price(links)
                            if gain > .5 and (best is None or gain > best[0] + .01):
                                best = (gain, places)
                        self.pos.update(old)
                    if best:
                        self.pos.update(best[1])
            if self.pos == before:
                break


def crossing(x1, y1, x2, y2, x3, y3, x4, y4):
    """Do the straight lines from 1 to 2 and from 3 to 4 cross?"""
    ax, ay, bx, by = x2 - x1, y2 - y1, x4 - x3, y4 - y3
    return (ax * (y3 - y1) - ay * (x3 - x1)) * (ax * (y4 - y1) - ay * (x4 - x1)) < 0 and (bx * (y1 - y3) - by * (x1 - x3)) * (bx * (y2 - y3) - by * (x2 - x3)) < 0


# ---------- where the lines run ----------

class Grid:
    """Free lines between the boxes, and the ways of the connections along them."""

    def __init__(self, scene, sizes, rows, gaps):
        self.scene, self.sizes, self.rows, self.gaps = scene, sizes, rows, gaps
        x0, y0 = min(p[0] for p in scene.pos.values()), min(p[1] for p in scene.pos.values())
        x0, y0 = x0 - x0 % 2, y0 - y0 % 2
        self.at = {b: (x - x0, y - y0) for b, (x, y) in scene.pos.items()}
        self.frames = {}
        for g in (g for g in scene.inside if g is not None and scene.inside[g]):
            depth, xs, ys = len(scene.chain(g)), [self.at[b][0] for b in scene.inside[g]], [self.at[b][1] for b in scene.inside[g]]
            self.frames[g] = (depth, min(xs), min(ys), max(xs), max(ys))
        self.line_up()
        self.lines, self.index, self.need, self.grow = [], [], [{}, {}], [{}, {}]
        for axis in (0, 1):
            last, lines = max(p[axis] for p in self.at.values()), []
            for p in range(-1, last + 2):
                low = max((f[0] for f in self.frames.values() if f[3 + axis] == p - 1), default=0)
                high = max((f[0] for f in self.frames.values() if f[1 + axis] == p + 1), default=0)
                fields = max((rows.get(b, 0) for b in self.at if axis and self.at[b][1] == p), default=0)
                lines += [(p, z) for z in (range(fields + 1) if fields else range(-low, high + 1))]
            self.lines.append(lines)
            self.index.append({line: n for n, line in enumerate(lines)})
        self.wide = [{}, {}]
        self.place = [[], []]
        self.settle()
        self.block, self.home = set(), {}
        for b, (p, q) in self.at.items():
            columns = [n for n, line in enumerate(self.lines[0]) if line[0] == p and (p % 2 or not line[1])]
            lanes = [n for n, line in enumerate(self.lines[1]) if line[0] == q and (q % 2 or not line[1] or rows.get(b))]
            self.block |= {(i, j) for i in columns for j in lanes}
            self.home[b] = (self.index[0][(p, 0)], self.index[1][(q, 0)])
        self.member = {}
        for bit, (g, f) in enumerate(self.frames.items()):
            for i, (p, z) in enumerate(self.lines[0]):
                if (f[1] - 1, f[0] - .5) < (p, z) < (f[3] + 1, .5 - f[0]):
                    for j, (q, y) in enumerate(self.lines[1]):
                        if (f[2] - 1, f[0] - .5) < (q, y) < (f[4] + 1, .5 - f[0]):
                            self.member[(i, j)] = self.member.get((i, j), 0) | 1 << bit
        self.used, self.through = {}, {}

    def line_up(self):
        """Frames that follow each other in the reading direction become panels of the same height or width."""
        axis = 0 if self.scene.right[None] else 1
        outer = [u for u in self.scene.units[None] if u in self.at or u in self.frames]
        reach = {u: (self.at[u][axis],) * 2 if u in self.at else (self.frames[u][1 + axis], self.frames[u][3 + axis]) for u in outer}
        groups = [u for u in outer if u in self.frames and all(v == u or reach[v][1] < reach[u][0] - 1 or reach[v][0] > reach[u][1] + 1 for v in outer)]
        if len(groups) > 1 and len(groups) == len(outer):
            low, high = min(p[1 - axis] for p in self.at.values()), max(p[1 - axis] for p in self.at.values())
            for g in groups:
                depth, *area = self.frames[g]
                area[1 - axis], area[3 - axis] = low, high
                self.frames[g] = (depth, *area)

    def settle(self):
        """Coordinates of all lines, from the room that boxes, names of frames and parallel lines need."""
        for axis in (0, 1):
            big, half = {}, any(p[axis] % 2 for p in self.at.values())
            for b, p in self.at.items():
                big[p[axis]] = max(big.get(p[axis], 0), self.sizes[b][axis])
            widest, last = max(big.values()), self.lines[axis][-1][0]
            cursor, out, self.wide[axis] = 0, [], {}
            for p, z in self.lines[axis]:
                if p % 2 == 0 and axis and self.table(p):
                    if z == 0:
                        top, cursor = cursor, cursor + big.get(p, 0)
                    out.append(top + (TABLE_HEAD / 2 if z == 0 else TABLE_HEAD + (z - .5) * TABLE_ROW))
                    continue
                named = HEAD - PAD if axis and z > 0 and p % 2 else 0      # the name of a frame stands above what is in it
                if p % 2 == 0 and z == 0:
                    room = widest if half else big.get(p, 0)
                else:
                    zones = [y for q, y in self.lines[axis] if q == p]
                    if z:
                        room = PAD + (HEAD - PAD if axis and z > 0 else 0)
                    elif p in (-1, last):
                        room = 0
                    else:
                        room = self.gaps[axis] if len(zones) == 1 else 40 if min(zones) < 0 < max(zones) else 34
                    if (p, z) in self.need[axis]:
                        clear = 64 if self.rows else 34 if z else 40
                        room = max(room, 2 * self.need[axis][(p, z)] + clear + (HEAD - PAD if axis and z > 0 else 0))
                    room += self.grow[axis].get((p, z), 0)
                self.wide[axis][(p, z)] = room
                out.append(cursor + (room + named) / 2)
                cursor += room
            self.place[axis] = out

    def table(self, q):
        return max((self.rows.get(b, 0) for b in self.at if self.at[b][1] == q), default=0)

    def box(self, b):
        """Place and size of a box in pixels."""
        i, j = self.home[b]
        w, h = self.sizes[b]
        y = self.place[1][j]
        return (self.place[0][i] - w / 2, y - TABLE_HEAD / 2 if self.rows.get(b) else y - h / 2, w, h)

    # ---------- one connection ----------

    def lead(self, a, b, fa, fb, back, along):
        """The cheapest way from box a to box b, as a list of grid points."""
        xs, ys, lines = self.place[0], self.place[1], self.lines
        start, goal = self.home[a], self.home[b]
        start, goal = (start[0], start[1] + (fa or 0)), (goal[0], goal[1] + (fb or 0))
        reach = xs[goal[0]] - xs[start[0]], ys[goal[1]] - ys[start[1]]
        length = math.hypot(*reach) or 1
        allow = 0
        for bit, g in enumerate(self.frames):
            allow |= (1 << bit) if b in self.scene.inside[g] else 0

        def side(d, box):
            """What it costs to leave or enter a box in this direction."""
            dx, dy = SIDES[d % 4]
            if a == b:
                return 400 if dy else 0          # out at the side, back in from above or below
            lateral, sharp = (dx if along else dy) == 0, self.scene.shapes[box] in ("decision", "hexagon")
            if self.rows.get(box) and dy:
                return 500
            if back:
                return 0 if lateral else 60
            return (26 * (1 - (dx * reach[0] + dy * reach[1]) / length) + (12 if lateral and not sharp else 0)) * (.6 if sharp else 1)

        heap, done, count = [], {}, 0
        for d in range(4):                       # a start counts as direction 4 to 7, so that a line may come back to its own box
            heapq.heappush(heap, (side(d, a), 0, start, d + 4, None, side(d, a)))
        while heap:
            _, _, point, d, parent, cost = heapq.heappop(heap)
            if (point, d) in done:
                continue
            done[(point, d)] = parent
            if point == goal and parent:
                way, state = [], (point, d)
                while state:
                    way.append(state[0])
                    state = done[state]
                return way[::-1]
            i, j = point
            for turn in (0,) if d > 3 else (0, 1, 3):
                e = (d + turn) % 4
                dx, dy = SIDES[e]
                to = (i + dx, j + dy)
                if not (0 <= to[0] < len(xs) and 0 <= to[1] < len(ys)) or to in self.block and to != goal or (to, e) in done:
                    continue
                step = (min(point, to), dx != 0)
                price = cost + abs(xs[to[0]] - xs[i]) + abs(ys[to[1]] - ys[j]) + 5 * self.used.get(step, 0)
                if d > 3 or to == goal:
                    price += self.used.get(step, 0) * (90 if self.scene.shapes[a if d > 3 else b] in ("decision", "hexagon") else 12)
                if turn:
                    price += TURN + 12 * (self.through.get((point, 0), 0) + self.through.get((point, 1), 0))
                elif d < 4:
                    price += CROSS * self.through.get((point, 0 if dx else 1), 0)
                was, now = self.member.get(point, 0), self.member.get(to, 0)
                if was != now:
                    price += 170 * bin(now & ~was & ~allow).count("1") + 120 * bin(was & ~now & allow).count("1")
                if to == goal:
                    price += side(e + 1 if a == b else e, b)
                count += 1
                rest = abs(xs[goal[0]] - xs[to[0]]) + abs(ys[goal[1]] - ys[to[1]])
                heapq.heappush(heap, (price + rest, count, to, e, (point, d), price))
        raise ValueError("no way was found for a line")

    def mark(self, way, sign):
        for n, (p, q) in enumerate(zip(way, way[1:])):
            step = (min(p, q), p[0] != q[0])
            self.used[step] = self.used.get(step, 0) + sign
            if n and (way[n - 1][0] == q[0] or way[n - 1][1] == q[1]):
                key = (p, 0 if p[0] == q[0] else 1)     # 0: passes straight up or down, 1: straight across
                self.through[key] = self.through.get(key, 0) + sign

    # ---------- lines that share a corridor ----------

    def separate(self, ways):
        """Give every stretch of every way its own distance from the grid line, so that no two lie on each other and none cross without need."""
        parts, part_of = [], {}                 # a part: [connection, axis, line, from, to, first step, last step]
        for n, way in ways.items():
            for k, (p, q) in enumerate(zip(way, way[1:])):
                axis = 0 if p[0] == q[0] else 1
                if not parts or parts[-1][0] != n or parts[-1][1] != axis:
                    parts.append([n, axis, p[axis], p[1 - axis], p[1 - axis], k, k])
                part = parts[-1]
                part[3], part[4], part[6] = min(part[3], q[1 - axis]), max(part[4], q[1 - axis]), k
                part_of[(n, k)] = len(parts) - 1
        before = {}                              # (part, part): the first lies left of or above the second
        users, corners = {}, {}
        for n, way in ways.items():
            for k, (p, q) in enumerate(zip(way, way[1:])):
                users.setdefault((min(p, q), max(p, q)), []).append((n, k))
                if k and way[k - 1][0] != q[0] and way[k - 1][1] != q[1]:
                    corners.setdefault(p, []).append((n, k))
        seen = set()
        for there in users.values():
            for x, (e, k) in enumerate(there):
                for f, m in there[x + 1:]:
                    if e != f and (e, f, k) not in seen:
                        self.compare(ways, e, k, f, m, seen, before, part_of)
        forks = []
        for p, there in corners.items():
            for x, (e, k) in enumerate(there):
                for f, m in there[x + 1:]:
                    if e == f:
                        continue
                    sign = lambda q: (max(-1, min(1, q[0] - p[0])), max(-1, min(1, q[1] - p[1])))
                    arms = [{sign(way[i - 1]), sign(way[i + 1])} for way, i in ((ways[e], k), (ways[f], m))]
                    same = arms[0] & arms[1]
                    for axis, low in ((0, (-1, 0)), (1, (0, -1))):
                        pe, pf, qe, qf = [next(part_of[(n, i)] for i in (at - 1, at) if parts[part_of[(n, i)]][1] == a) for a in (axis, 1 - axis) for n,
                                          at in ((e, k), (f, m))]
                        pe, pf, qe, qf = (pe, pf, qe, qf) if low in arms[0] else (pf, pe, qf, qe)
                        if not same and (pf, pe) not in before:      # the corners only touch: the one that comes from the left stays left
                            before[(pe, pf)] = True
                        elif len(same) == 1 and low not in same and (-low[0], -low[1]) not in same:
                            forks.append((pe, pf, qe, qf))           # they part to the left and to the right
        groups, shift = {}, {}
        for x, part in enumerate(parts):
            groups.setdefault((part[1], part[2]), []).append(x)
        for _ in range(4):
            for (axis, line), members in groups.items():
                straight = {x for x in members if parts[x][5] == 0 and parts[x][6] == len(ways[parts[x][0]]) - 2}
                tight = axis == 1 and self.lines[1][line][1] and self.lines[1][line][0] % 2 == 0
                shift.update(spread(members, [p for p in before if p[0] in members and p[1] in members], straight, 9 if tight else STEP))
            swapped = [(qe, qf) for pe, pf, qe, qf in forks if shift[pe] > shift[pf] and (qe, qf) not in before and (qf, qe) not in before]
            if not swapped:
                break
            before.update(dict.fromkeys(swapped, True))              # where two lines had to swap sides, they also need a distance the other way
        return parts, shift

    def compare(self, ways, e, k, f, m, seen, before, part_of):
        """Two connections share a stretch: find out on which side each one leaves it, and keep that order all along."""
        we, wf = ways[e], ways[f]
        way = 1 if we[k] == wf[m] else -1
        at = lambda i: m + (i - k) if way == 1 else m + 1 - (i - k)    # point i of the first is point at(i) of the second
        low, high = k, k + 1
        while low > 0 and 0 <= at(low - 1) < len(wf) and we[low - 1] == wf[at(low - 1)]:
            low -= 1
        while high < len(we) - 1 and 0 <= at(high + 1) < len(wf) and we[high + 1] == wf[at(high + 1)]:
            high += 1

        def leaves(points, i, to, along):
            if not 0 <= to < len(points):
                return None
            vx, vy = points[to][0] - points[i][0], points[to][1] - points[i][1]
            side = along[0] * vy - along[1] * vx
            return (side > 0) - (side < 0)       # -1: to the left of the way, 1: to the right

        head = (we[high][0] - we[high - 1][0], we[high][1] - we[high - 1][1])
        tail = (we[low + 1][0] - we[low][0], we[low + 1][1] - we[low][1])
        order = 0
        for pair in ((leaves(we, high, high + 1, head), leaves(wf, at(high), at(high) + way, head)),
                     (leaves(we, low, low - 1, tail), leaves(wf, at(low), at(low) - way, tail))):
            if None not in pair and pair[0] != pair[1] and not order:
                order = -1 if pair[0] < pair[1] else 1
        order = order or (-1 if e < f else 1)
        for i in range(low, high):
            seen.add((e, f, i))
            dx, dy = we[i + 1][0] - we[i][0], we[i + 1][1] - we[i][1]
            first = (order < 0) == (dx > 0 or dy < 0)
            pe, pf = part_of[(e, i)], part_of[(f, at(i) if way == 1 else at(i) - 1)]
            before[(pe, pf) if first else (pf, pe)] = True


def spread(members, pairs, fixed, step):
    """Distances from the common line: parallel stretches lie `step` apart around the middle. A straight connection stays in the middle if it can."""
    after, count = {m: [] for m in members}, {m: 0 for m in members}
    for a, b in pairs:
        after[a].append(b)
        count[b] += 1
    order, left = [], dict(count)
    while left:
        m = min(left, key=lambda x: (left[x], x))            # with a circle in the order, the least blocked goes first
        del left[m]
        order.append(m)
        for b in after[m]:
            if b in left:
                left[b] -= 1
    place = {m: n for n, m in enumerate(order)}
    pairs = [(a, b) if place[a] < place[b] else (b, a) for a, b in pairs]
    first, last = {m: 0 for m in members}, {m: 0 for m in members}
    for a, b in sorted(pairs, key=lambda p: place[p[0]]):
        first[b] = max(first[b], first[a] + 1)
    for a, b in sorted(pairs, key=lambda p: -place[p[1]]):
        last[a] = max(last[a], last[b] + 1)
    middle = {m: (first[m] - last[m]) * step / 2 for m in members}
    if not fixed or any(a in fixed and b in fixed for a, b in pairs):
        return middle
    out = {m: 0 if m in fixed else middle[m] for m in members}
    for _ in range(60):
        moved = False
        for a, b in pairs:
            lack = step - (out[b] - out[a])
            if lack > .01:
                moved = True
                if a in fixed:
                    out[b] += lack
                elif b in fixed:
                    out[a] -= lack
                else:
                    out[a], out[b] = out[a] - lack / 2, out[b] + lack / 2
        if not moved:
            return out if max(map(abs, out.values())) <= 2 * step else middle
    return middle


# ---------- from the grid to pixels ----------

TABLE_HEAD, TABLE_ROW = 34, 24


def outline(shape, box, side, off):
    """The point where a line meets the edge of a shape. `side`: 0 right, 1 bottom, 2 left, 3 top. `off`: distance from the middle of that side."""
    x, y, w, h = box
    half, deep = (h / 2, w / 2) if side % 2 == 0 else (w / 2, h / 2)
    part, cut = min(abs(off) / half, 1), 0
    if shape == "decision":
        cut = deep * part
    elif shape == "hexagon" and side % 2 == 0:
        cut = NOTCH * part
    elif shape in ("round", "start", "end") and side % 2 == 0 or shape in ("start", "end"):
        cut = half - math.sqrt(max(half * half - off * off, 0))
    elif shape == "database" and side % 2 or shape == "queue" and side % 2 == 0:
        cut = DISH * (1 - math.sqrt(1 - part * part))
    dx, dy = SIDES[side]
    return x + w / 2 + dx * (deep - cut) + (off if dy else 0), y + h / 2 + dy * (deep - cut) + (off if dx else 0)


def apart(a, b, room=0):
    return a[0] >= b[2] + room or b[0] >= a[2] + room or a[1] >= b[3] + room or b[1] >= a[3] + room


def solve(scene, sizes, rows, gaps):
    """Lead all connections and move parallel ones apart. The labels come later, because they matter only for the best layouts."""
    plan = Plan()
    plan.natural, links, flow = dict(sizes), scene.links, []
    grid = plan.grid = Grid(scene, sizes, rows, gaps)
    for n, (a, b) in enumerate(links):
        (x1, y1), (x2, y2) = grid.at[a], grid.at[b]
        along = scene.right[scene.shared(a, b)[0]] if a != b else True
        back = a != b and ((x2 - x1) if along else (y2 - y1)) < 0
        flow.append((back, abs(x2 - x1) + abs(y2 - y1) + (0 if x1 == x2 or y1 == y2 else 1), n, along))
    plan.ways = {}
    for again in range(3):
        for back, _, n, along in sorted(flow):
            if again:
                grid.mark(plan.ways[n], -1)
            plan.ways[n] = grid.lead(*links[n], *scene.fields[n], back, along)
            grid.mark(plan.ways[n], 1)
    plan.parts, plan.shift = grid.separate(plan.ways)
    fit(plan, links)
    return plan


def fit(plan, links):
    """Make lines and boxes as wide as the distances between parallel connections ask for, and work out all places."""
    grid = plan.grid
    grid.need, grid.sizes = [{}, {}], dict(plan.natural)
    for x, (n, axis, line, _, _, k1, k2) in enumerate(plan.parts):
        key, off = grid.lines[axis][line], abs(plan.shift[x])
        grid.need[axis][key] = max(grid.need[axis].get(key, 0), off)
        for box, ends in ((links[n][0], k1 == 0), (links[n][1], k2 == len(plan.ways[n]) - 2)):
            if ends and not grid.rows.get(box):
                size = list(grid.sizes[box])     # lines meet a box on the straight part of its side, not at a round or pointed corner
                corner = {("round", 0): size[1], ("hexagon", 0): 2 * NOTCH, ("queue", 0): 2 * DISH, ("database", 1): 2 * DISH}.get((grid.scene.shapes[box], axis), 14)
                if off and size[axis] < 2 * off + corner + 8:
                    size[axis] = 2 * off + corner + 8
                    grid.sizes[box] = tuple(size)
    grid.settle()
    trace(plan, links)


def label(plan, links, labels):
    """Find a free place for every label and every name of a frame. Where there is none, make room for it."""
    for _ in range(3 * len(links) + 3 * len(plan.frames) + 3):
        plan.lost = write(plan, links, labels)
        if plan.tight:                           # a line runs through the name of a frame, or the name is longer than the frame
            g, lack = plan.tight[0]
            depth, x0, _, x1, _ = plan.grid.frames[g]
            for line in ((x0 - 1, depth), (x1 + 1, -depth)):
                plan.grid.grow[0][line] = plan.grid.grow[0].get(line, 0) + lack
            fit(plan, links)
        elif plan.lost:
            widen(plan, links, labels, plan.lost[0])
        else:
            return


def trace(plan, links):
    """Turn the ways into points, now that all places are known."""
    grid, ways, parts, shift = plan.grid, plan.ways, plan.parts, plan.shift
    plan.boxes = {b: grid.box(b) for b in grid.at}
    plan.lines, plan.bends = {}, 0
    mine = {}
    for x, part in enumerate(parts):
        mine.setdefault(part[0], []).append(x)
    for n, way in ways.items():
        (a, b), places = links[n], []
        for x in mine[n]:
            places.append((parts[x][1], grid.place[parts[x][1]][parts[x][2]] + shift[x]))
        points = []
        for box, axis, value, p, q in ((a, *places[0], way[0], way[1]), (b, *places[-1], way[-1], way[-2])):
            side = SIDES.index((max(-1, min(1, q[0] - p[0])), max(-1, min(1, q[1] - p[1]))))
            x, y, w, h = plan.boxes[box]
            points.append(outline(grid.scene.shapes[box], plan.boxes[box], side, value - (y + h / 2 if axis else x + w / 2)))
        middle = [(u[1], v[1]) if u[0] == 0 else (v[1], u[1]) for u, v in zip(places, places[1:])]
        plan.lines[n] = [points[0]] + middle + [points[1]]
        plan.bends += len(middle)
    plan.crossings = 0
    flat = [(n, a, b) for n, line in plan.lines.items() for a, b in zip(line, line[1:])]
    for n, a, b in flat:
        if a[1] == b[1]:
            for m, c, d in flat:
                if n != m and c[0] == d[0] and min(a[0], b[0]) < c[0] < max(a[0], b[0]) and min(c[1], d[1]) < a[1] < max(c[1], d[1]):
                    plan.crossings += 1
    plan.frames = {}
    for g, (depth, x0, y0, x1, y1) in grid.frames.items():
        left, right = [grid.place[0][grid.index[0][(p, z)]] + s * grid.wide[0][(p, z)] / 2 for p, z, s in ((x0 - 1, depth, -1), (x1 + 1, -depth, 1))]
        low = grid.place[1][grid.index[1][(y1 + 1, -depth)]] + grid.wide[1][(y1 + 1, -depth)] / 2
        top = grid.place[1][grid.index[1][(y0 - 1, depth)]] - grid.wide[1][(y0 - 1, depth)] / 2 - (HEAD - PAD) / 2
        plan.frames[g] = (left, top, right - left, low - top)
    spots = [(x, y, x + w, y + h) for x, y, w, h in list(plan.boxes.values()) + list(plan.frames.values())]
    spots += [(x, y, x, y) for line in plan.lines.values() for x, y in line]
    plan.edge = [min(s[0] for s in spots), min(s[1] for s in spots), max(s[2] for s in spots), max(s[3] for s in spots)]


def write(plan, links, labels, only=None):
    """Find a free place for the names of frames and for the labels of connections. Returns the connections whose label found none."""
    stretch = [(n, (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))) for n, line in plan.lines.items() for a, b in zip(line, line[1:])]
    solid = [(x, y, x + w, y + h) for x, y, w, h in plan.boxes.values()]
    for x, y, w, h in plan.frames.values():
        solid += [(x, y, x + w, y), (x, y + h, x + w, y + h), (x, y, x, y + h), (x + w, y, x + w, y + h)]
    plan.names, plan.tight = {}, []
    for g, (x, y, w, h) in plan.frames.items():
        wide, high = plan.grid.scene.names[g]
        cuts = sorted({s[0] for _, s in stretch if s[0] == s[2] and s[1] < y + 26 and s[3] > y + 5 and x < s[0] < x + w})
        edges = list(zip([x + 9] + cuts, cuts + [x + w - 9]))
        at = next((a + 5 for a, b in edges if b - a >= wide + 10), None)
        if at is None:
            plan.tight.append((g, wide + 11 - max(edges[0][1] - edges[0][0], edges[-1][1] - edges[-1][0])))
            at = x + 14
        plan.names[g] = (at, y + 9, wide, high)
        solid.append((at, y + 9, at + wide, y + 9 + high))
    plan.labels, lost = {}, []
    many = {}
    for n, (a, b) in enumerate(links):
        many[a] = many.get(a, 0) + bool(labels[n])
    for n in sorted((n for n in range(len(links)) if labels[n] and only in (None, n)), key=lambda n: (many[links[n][0]] < 2, -labels[n][0], n)):
        mine = [plan.boxes[b] for b in links[n]]
        spot = find(plan.lines[n], labels[n], many[links[n][0]] > 1, n, stretch, solid, [(x, y, x + w, y + h) for x, y, w, h in mine])
        if spot:
            plan.labels[n] = spot                # left, top, width, height, and the side that the lines of text keep to
            solid.append((spot[0], spot[1], spot[0] + spot[2], spot[1] + spot[3]))
        else:
            lost.append(n)
    return lost


def find(line, size, early, n, stretch, solid, mine):
    """The best free place beside a line: near its start if several labelled lines leave the same box, otherwise near its middle."""
    w, h = size
    total = sum(math.dist(a, b) for a, b in zip(line, line[1:]))
    best, walked = None, 0
    for a, b in zip(line, line[1:]):
        long, flat, sign = math.dist(a, b), a[1] == b[1], 1 if (b[0] - a[0]) + (b[1] - a[1]) > 0 else -1
        need, reach = w if flat else h, (min(a[0], b[0]) - w - 20, min(a[1], b[1]) - h - 20, max(a[0], b[0]) + w + 20, max(a[1], b[1]) + h + 20)
        near = [s for s in solid if not apart(reach, s)]
        lines = [(s, 3 if m == n else 9) for m, s in stretch if not apart(reach, s)]
        for k in range(int(max(long - need - 18, 0) // 7) + 1):
            along = 8 + k * 7 if long >= need + 18 else (long - need) / 2
            for side in (0, 1):
                if flat:
                    x, y = a[0] + along if sign > 0 else a[0] - along - w, a[1] + 5 if side else a[1] - 5 - h
                else:
                    x, y = a[0] - 7 - w if side else a[0] + 7, a[1] + along if sign > 0 else a[1] - along - h
                spot, middle = (x, y, x + w, y + h), walked + along + need / 2
                price = (.4 * middle if early else .25 * abs(middle - total / 2)) + 5 * side + (0 if flat else 14) + (0 if long >= need + 18 else 30)
                if best and price >= best[0] or not all(apart(spot, s, 4) for s in near) or not all(apart(spot, s, room) for s, room in lines):
                    continue
                price += 14 * sum(not apart(spot, s, 9) for s in near if s not in mine)
                if not best or price < best[0]:
                    best = (price, (x, y, w, h, "middle" if flat else "end" if side else "start"))
        walked += long
    return best and best[1]


def widen(plan, links, labels, n):
    """No place for the label of connection n. Make room beside one of its stretches: lengthen it, push its neighbours away, widen the gap."""
    grid, trials = plan.grid, []
    parts, line = [x for x, part in enumerate(plan.parts) if part[0] == n], plan.lines[n]
    for x, a, b in zip(parts, line, line[1:]):
        _, axis, at, low, high, _, _ = plan.parts[x]
        across = [k for k in range(low, high + 1) if grid.lines[1 - axis][k][0] % 2]
        across = [k for k in across if not grid.lines[1 - axis][k][1]] or across
        lack = max(0, labels[n][1 - axis] + 20 - math.dist(a, b))
        if not across:
            continue
        long = (1 - axis, grid.lines[1 - axis][across[len(across) // 2]])
        for side in (1, -1):
            beside = [y for y, part in enumerate(plan.parts) if part[1:3] == [axis, at] and side * (plan.shift[y] - plan.shift[x]) > 0]
            room = min((side * (plan.shift[y] - plan.shift[x]) for y in beside), default=None)
            push = 0 if room is None else max(0, labels[n][axis] + 18 - room)
            if push and axis and grid.table(grid.lines[1][at][0]):
                continue                         # a line of a table belongs to its row and cannot move away
            free = grid.lines[axis][at][0] % 2
            next_to = grid.lines[axis][at if free else max(0, min(at + side, len(grid.lines[axis]) - 1))]
            whole = max(0, labels[n][1 - axis] + 18 - grid.wide[1 - axis][long[1]] - lack)     # room between two frames
            for longer in sorted({0, 16, 34, 60, whole, 2 * whole, 130, 200}):
                for more in (0, 16, 32, 56, 90, 130, 190, 280):
                    trials.append((lack + longer + push + 1.2 * more, len(trials), axis, long, lack + longer, beside, side * push, next_to, more * (1 + free)))
    grown, shift = [dict(g) for g in grid.grow], dict(plan.shift)
    for _, _, axis, long, lack, beside, push, next_to, more in sorted(trials):
        grid.grow, plan.shift = [dict(g) for g in grown], dict(shift)
        grid.grow[long[0]][long[1]] = grid.grow[long[0]].get(long[1], 0) + lack
        for y in beside:
            plan.shift[y] += push
        grid.grow[axis][next_to] = grid.grow[axis].get(next_to, 0) + more
        fit(plan, links)
        if n not in write(plan, links, labels, n) and n not in write(plan, links, labels):
            return
    raise ValueError(f"no place was found for the label of a connection from {links[n][0]!r} to {links[n][1]!r}. Shorten it")


def best(boxes, links, parent, shapes, sizes, rows, fields, labels, names, back, both, direction, gaps):
    """Try both reading directions and keep the picture that is easiest to read."""
    groups, plans = [u for u in parent if isinstance(u, int)], []
    half = not groups and not any(rows.values())
    average = [sum(s[k] for s in sizes.values()) / len(sizes) for k in (0, 1)]

    def attempt(right, turned, skip, flip):
        scene = Scene(boxes, links, parent, shapes, None)
        scene.fields, scene.names, scene.back, scene.both = fields, names, skip, both
        scene.cell = [(average[k] + gaps[right][k]) / 2 for k in (0, 1)]
        scene.begin(right, turned, skip, half, flip)
        scene.improve(half)
        plan = solve(scene, sizes, rows, gaps[right])
        plan.right = right
        plans.append((judge(plan), len(plans), plan))
        return plans[-1][0]

    for right in ((True, False) if direction is None else (direction,)):
        cost, skip, flip = min((attempt(right, set(), skip, flip), len(skip), flip) for skip in ((set(), back) if back else (set(),)) for flip in (False, True))
        turned = set()
        for g in groups:                         # does a group read better the other way?
            other = attempt(right, turned ^ {g}, back if skip else set(), flip)
            if other < cost:
                turned, cost = turned ^ {g}, other
    winner = trouble = None
    for cost, _, plan in sorted(plans, key=lambda p: p[:2]):
        if winner and cost >= winner[0]:
            break
        try:
            label(plan, links, labels)
        except ValueError as e:
            trouble = e
            continue
        cost = judge(plan)
        if not winner or cost < winner[0]:
            winner = (cost, plan)
    if not winner:
        raise trouble
    return winner[1]


def judge(plan):
    """The lower the better: few crossings and bends, short lines, a shape that fits a page or a slide."""
    x0, y0, x1, y1 = plan.edge
    w, h = x1 - x0, y1 - y0
    length = sum(math.dist(a, b) for line in plan.lines.values() for a, b in zip(line, line[1:]))
    return 5000 * len(getattr(plan, "lost", ())) + 60 * plan.crossings + 14 * plan.bends + .06 * length + .16 * (w + h) + 160 * max(0,
            abs(math.log(max(w, 1) / max(h, 1) / 1.4)) - .45)
