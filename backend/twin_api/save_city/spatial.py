"""Nearest receiving cells by exact distance on the allocation grid."""

from dataclasses import dataclass
from heapq import heappop, heappush


@dataclass(slots=True)
class _Node:
    cell: int
    x: float
    y: float
    bounds: tuple[float, float, float, float]
    left: int | None
    right: int | None
    parent: int | None
    has_room: bool = True
    available: int = 1


class ReceivingCells:
    def __init__(self, cells, width: int, dx: float, dy: float) -> None:
        self.width, self.dx, self.dy = width, dx, dy
        self.nodes: list[_Node] = []
        self.root = self._build([(i, i % width, i // width) for i in cells], 0, None)

    def _build(self, points, depth: int, parent: int | None) -> int | None:
        if not points:
            return None
        points.sort(key=lambda p: (p[1 + depth % 2], p[0]))
        half = len(points) // 2
        cell, x, y = points[half]
        index = len(self.nodes)
        node = _Node(cell, x, y, (x, y, x, y), None, None, parent, available=len(points))
        self.nodes.append(node)
        node.left = self._build(points[:half], depth + 1, index)
        node.right = self._build(points[half + 1:], depth + 1, index)
        for i in (node.left, node.right):
            if i is not None:
                ax, ay, bx, by = node.bounds
                cx, cy, dx, dy = self.nodes[i].bounds
                node.bounds = min(ax, cx), min(ay, cy), max(bx, dx), max(by, dy)
        return index

    def _close_cell(self, index: int) -> None:
        self.nodes[index].has_room = False
        while index is not None:
            node = self.nodes[index]
            node.available -= 1
            index = node.parent

    def ordered(self, origin: int, room: dict | None = None):
        """Yield (squared distance, cell), using the existing allocator's cell-index tie-break."""
        if self.root is None:
            return
        y, x = divmod(origin, self.width)
        queue = [(0.0, 0, self.root, self.root)]

        def push_subtree(index):
            if index is not None:
                west, south, east, north = self.nodes[index].bounds
                dx = max(west - x, x - east, 0)
                dy = max(south - y, y - north, 0)
                heappush(queue, ((dx * self.dx) ** 2 + (dy * self.dy) ** 2, 0, index, index))

        while queue:
            distance, is_cell, _, index = heappop(queue)
            node = self.nodes[index]
            if is_cell:
                yield distance, node.cell
            elif room is None or node.available > 0:
                if room is not None and node.has_room and room[node.cell] <= 1e-9:
                    self._close_cell(index)
                if room is None or node.has_room:
                    distance = ((node.x - x) * self.dx) ** 2 + ((node.y - y) * self.dy) ** 2
                    heappush(queue, (distance, 1, node.cell, index))
                push_subtree(node.left)
                push_subtree(node.right)
