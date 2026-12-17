
from database import get_db


def get_escalated_complaints():

    with get_db() as db:

        complaints = db.execute("""
            SELECT
                complaints.*,
                users.name AS resident_name,

                (
                    SELECT COUNT(*)
                    FROM votes
                    WHERE votes.complaint_id =
                          complaints.complaint_id
                ) AS vote_count,

                CASE

                    WHEN (
                        complaints.priority = 1
                        AND complaints.status NOT IN (
                            'Resolved', 'Rejected'
                        )
                        AND datetime(complaints.created_at)
                            <= datetime('now', '-2 days')
                    )
                    OR (
                        SELECT COUNT(*)
                        FROM votes
                        WHERE votes.complaint_id =
                              complaints.complaint_id
                    ) >= 10
                    THEN 'High'

                    WHEN (
                        complaints.status = 'Pending'
                        AND datetime(complaints.created_at)
                            <= datetime('now', '-5 days')
                    )
                    THEN 'Medium'

                END AS escalation_level

            FROM complaints

            JOIN users
                ON complaints.user_id = users.id

            WHERE
                complaints.status NOT IN (
                    'Resolved', 'Rejected'
                )

                AND (
                    (
                        complaints.priority = 1
                        AND datetime(complaints.created_at)
                            <= datetime('now', '-2 days')
                    )

                    OR (
                        SELECT COUNT(*)
                        FROM votes
                        WHERE votes.complaint_id =
                              complaints.complaint_id
                    ) >= 10

                    OR (
                        complaints.status = 'Pending'
                        AND datetime(complaints.created_at)
                            <= datetime('now', '-5 days')
                    )
                )

            ORDER BY
                CASE
                    WHEN (
                        (
                            complaints.priority = 1
                            AND datetime(complaints.created_at)
                                <= datetime('now', '-2 days')
                        )
                        OR (
                            SELECT COUNT(*)
                            FROM votes
                            WHERE votes.complaint_id =
                                  complaints.complaint_id
                        ) >= 10
                    )
                    THEN 1
                    ELSE 2
                END,

                complaints.created_at ASC

        """).fetchall()

    return complaints
