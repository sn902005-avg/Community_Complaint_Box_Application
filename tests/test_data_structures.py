
import unittest

from data_structures import (
    Complaint,
    ComplaintLinkedList,
    ComplaintPriorityQueue
)


class TestComplaintDataStructures(unittest.TestCase):

    def setUp(self):
        self.c1 = Complaint(
            "CC001", "Ravi", "Ward 1",
            "Garbage", 2, "Garbage near market"
        )

        self.c2 = Complaint(
            "CC002", "Anil", "Ward 2",
            "Water", 1, "Water supply problem"
        )

        self.c3 = Complaint(
            "CC003", "Meena", "Ward 3",
            "Road", 3, "Minor pothole"
        )

    def test_linked_list(self):
        linked_list = ComplaintLinkedList()

        linked_list.append(self.c1)
        linked_list.append(self.c2)

        self.assertEqual(linked_list.size(), 2)
        self.assertEqual(
            linked_list.search("CC001"),
            self.c1
        )

        self.assertTrue(linked_list.delete("CC001"))
        self.assertIsNone(linked_list.search("CC001"))
        self.assertEqual(linked_list.size(), 1)

    def test_priority_queue(self):
        queue = ComplaintPriorityQueue()

        queue.enqueue(self.c1)
        queue.enqueue(self.c2)
        queue.enqueue(self.c3)

        self.assertEqual(queue.size(), 3)

        # High priority should be processed first.
        self.assertEqual(
            queue.dequeue().complaint_id,
            "CC002"
        )

        self.assertEqual(
            queue.dequeue().complaint_id,
            "CC001"
        )

        self.assertEqual(
            queue.dequeue().complaint_id,
            "CC003"
        )

        self.assertTrue(queue.is_empty())

    def test_fifo_for_same_priority(self):
        queue = ComplaintPriorityQueue()

        first = Complaint(
            "CC004", "A", "Ward 1",
            "Water", 1, "First complaint"
        )

        second = Complaint(
            "CC005", "B", "Ward 2",
            "Water", 1, "Second complaint"
        )

        queue.enqueue(first)
        queue.enqueue(second)

        self.assertEqual(
            queue.dequeue().complaint_id,
            "CC004"
        )

        self.assertEqual(
            queue.dequeue().complaint_id,
            "CC005"
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
