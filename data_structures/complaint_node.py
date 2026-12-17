
class Complaint:
    """
    Stores the details of one civic complaint.
    Equivalent to a C structure (struct).
    """

    def __init__(
        self,
        complaint_id,
        resident_name,
        ward_area,
        category,
        priority,
        description,
        status="Pending"
    ):
        self.complaint_id = complaint_id
        self.resident_name = resident_name
        self.ward_area = ward_area
        self.category = category
        self.priority = int(priority)
        self.description = description
        self.status = status

        if self.priority not in (1, 2, 3):
            raise ValueError("Priority must be 1, 2, or 3.")

    def __repr__(self):
        return (
            f"Complaint("
            f"id={self.complaint_id}, "
            f"category={self.category}, "
            f"priority={self.priority}, "
            f"status={self.status})"
        )


class ComplaintNode:
    """
    A node in the singly linked list.
    Each node stores one complaint and a reference
    to the next node.
    """

    def __init__(self, complaint):
        self.complaint = complaint
        self.next = None
