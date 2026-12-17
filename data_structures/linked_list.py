
from data_structures.complaint_node import ComplaintNode


class ComplaintLinkedList:

    def __init__(self):
        self.head = None
        self.tail = None
        self.count = 0

    def append(self, complaint):
        """Add a complaint at the end of the list."""

        new_node = ComplaintNode(complaint)

        if self.head is None:
            self.head = new_node
            self.tail = new_node
        else:
            self.tail.next = new_node
            self.tail = new_node

        self.count += 1

    def search(self, complaint_id):
        """Find a complaint using its unique ID."""

        current = self.head

        while current is not None:
            if current.complaint.complaint_id == complaint_id:
                return current.complaint

            current = current.next

        return None

    def delete(self, complaint_id):
        """Delete a complaint using its unique ID."""

        current = self.head
        previous = None

        while current is not None:

            if current.complaint.complaint_id == complaint_id:

                if previous is None:
                    self.head = current.next
                else:
                    previous.next = current.next

                if current is self.tail:
                    self.tail = previous

                self.count -= 1
                return True

            previous = current
            current = current.next

        return False

    def display(self):
        """Return all complaints as a Python list."""

        complaints = []
        current = self.head

        while current is not None:
            complaints.append(current.complaint)
            current = current.next

        return complaints

    def size(self):
        """Return the number of complaints."""

        return self.count

    def is_empty(self):
        """Check whether the linked list is empty."""

        return self.head is None

    def clear(self):
        """Remove all complaints from the linked list."""

        self.head = None
        self.tail = None
        self.count = 0
