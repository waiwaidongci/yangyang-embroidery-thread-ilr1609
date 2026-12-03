"""配包组与确认事件的持久化访问；所有写操作在同一条连接的行锁内完成。"""
from uuid import uuid4

from psycopg.types.json import Jsonb

from src.errors import Problem


def create_group(conn, run_id, frame_key, workers, baseline, center, distance_before,
                 packs, actor_id):
    motif, frame = frame_key
    row = conn.execute(
        """INSERT INTO rework_groups
        (id,run_id,motif,frame,workers,baseline_counts,center,distance_before,packs,created_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (run_id,motif,frame) DO NOTHING
        RETURNING *""",
        (uuid4(), run_id, motif, frame, workers, Jsonb(baseline), Jsonb(center),
         distance_before, Jsonb(packs), actor_id),
    ).fetchone()
    if row is None:
        raise Problem(409, "rework_group_exists", "This frame already has a rework group.")
    return row


def get_group(conn, group_id, *, lock=False):
    statement = "SELECT * FROM rework_groups WHERE id=%s FOR UPDATE" if lock \
        else "SELECT * FROM rework_groups WHERE id=%s"
    row = conn.execute(statement, (group_id,)).fetchone()
    if row is None:
        raise Problem(404, "rework_group_missing", "Rework group was not found.")
    return row


def list_groups(conn, run_id, limit, offset):
    return conn.execute(
        """SELECT * FROM rework_groups WHERE run_id=%s
        ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s""",
        (run_id, limit, offset),
    ).fetchall()


def save_group(conn, group):
    conn.execute(
        """UPDATE rework_groups SET status=%s, packs=%s, revalidation=%s, updated_at=now()
        WHERE id=%s""",
        (group["status"], Jsonb(group["packs"]),
         Jsonb(group["revalidation"]) if group["revalidation"] is not None else None,
         group["id"]),
    )


def next_seq(conn, group_id):
    value = conn.execute(
        "SELECT coalesce(max(seq),0)+1 AS next FROM rework_events WHERE group_id=%s",
        (group_id,),
    ).fetchone()
    return value["next"]


def record_event(conn, group_id, seq, action, actor_id, payload):
    return conn.execute(
        """INSERT INTO rework_events(group_id,seq,action,actor_id,payload)
        VALUES (%s,%s,%s,%s,%s) RETURNING id,seq,action,payload,created_at""",
        (group_id, seq, action, actor_id, Jsonb(payload)),
    ).fetchone()


def list_events(conn, group_id):
    return conn.execute(
        """SELECT e.seq,e.action,e.payload,e.created_at,u.username AS actor
        FROM rework_events e LEFT JOIN users u ON u.id=e.actor_id
        WHERE e.group_id=%s ORDER BY e.seq""",
        (group_id,),
    ).fetchall()
