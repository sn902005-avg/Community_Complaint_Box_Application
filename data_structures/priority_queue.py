
import heapq
from itertools import count


class ComplaintPriorityQueue:

    def __init__(self):
        self._heap = []
        self._counter = count()

    def enqueue(self, complaint):
        """Insert a complaint into the priority queue."""

        priority = int(complaint.priority)

        if priority not in (1, 2, 3):
            raise ValueError("Priority must be 1, 2, or 3.")

        sequence = next(self._counter)

        heapq.heappush(
            self._heap,
            (priority, sequence, complaint)
        )

    def dequeue(self):
        """Remove and return the highest-priority complaint."""

        if self.is_empty():
            return None

        priority, sequence, complaint = heapq.heappop(
            self._heap
        )

        return complaint

    def peek(self):
        """View the next complaint without removing it."""

        if self.is_empty():
            return None

        return self._heap[0][2]

    def is_empty(self):
        return len(self._heap) == 0

    def size(self):
        return len(self._heap)

    def clear(self):
        self._heap.clear()
        self._counter = count()

    def get_all_sorted(self):
        """
        Return complaints in processing order
        without modifying the original queue.
        """

        return [
            item[2]
            for item in sorted(self._heap)
        ]
