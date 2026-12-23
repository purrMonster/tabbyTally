"""Groups: their names, who is in them, and invitations. The database decides which groups a person may touch."""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
import psycopg
from pydantic import BaseModel, Field

from .access import as_person, database, signed_in
from .database import record

routes = APIRouter(prefix='/api/groups')


class Name(BaseModel):
    name: str = Field(min_length=1, max_length=60, pattern=r'\S')


class Someone(BaseModel):
    username: str = Field(min_length=1, max_length=100)


class Answer(BaseModel):
    join: bool


def not_yours():
    return HTTPException(404, 'That is not one of your groups.')


def invitations(db):
    return db.execute('SELECT id,name,invited_by FROM ledger.my_invitations ORDER BY name,id').fetchall()


@routes.get('')
def groups(me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        found = db.execute('SELECT id,name FROM ledger.groups ORDER BY name,id').fetchall()
        everybody = db.execute('SELECT group_id,id,username,name,color,joined FROM ledger.my_group_people ORDER BY joined DESC,name,username').fetchall()
        return {'groups': [g | {'people': [p for p in everybody if p['group_id'] == g['id']]} for g in found], 'invitations': invitations(db)}


@routes.post('')
def make(body: Name, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        made = db.execute('SELECT ledger.make_group(%s) AS id', (body.name,)).fetchone()['id']
        record(db, me['id'], me['name'], 'group_made', made, name=body.name.strip())
    return {'id': made}


@routes.patch('/{group_id}')
def rename(group_id: UUID, body: Name, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        if not db.execute('UPDATE ledger.groups SET name=%s WHERE id=%s RETURNING id', (body.name.strip(), group_id)).fetchone():
            raise not_yours()
        record(db, me['id'], me['name'], 'group_renamed', group_id, name=body.name.strip())
    return {'ok': True}


@routes.post('/{group_id}/people')
def invite(group_id: UUID, body: Someone, me=Depends(signed_in), db=Depends(database)):
    """They have to say yes themselves before they are in."""
    with as_person(db, me):
        if not db.execute('SELECT 1 FROM ledger.groups WHERE id=%s', (group_id,)).fetchone():
            raise not_yours()
        other = db.execute('SELECT id FROM ledger.people WHERE username=%s', (body.username.strip().lower(),)).fetchone()
        if not other:
            raise HTTPException(400, 'Nobody here has that username. New people are added with the people script first.')
        try:
            with db.transaction():
                db.execute('INSERT INTO ledger.group_members(group_id,person_id,invited_by) VALUES (%s,%s,%s)', (group_id, other['id'], me['id']))
        except psycopg.errors.UniqueViolation:
            raise HTTPException(400, 'They are already in this group or have an invitation.') from None
        record(db, me['id'], me['name'], 'group_invited', group_id, person=str(other['id']))
    return {'ok': True}


@routes.post('/{group_id}/people/{person_id}/withdraw')
def withdraw(group_id: UUID, person_id: UUID, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        if not db.execute('DELETE FROM ledger.group_members WHERE group_id=%s AND person_id=%s AND joined_at IS NULL RETURNING person_id',
                          (group_id, person_id)).fetchone():
            raise HTTPException(404, 'There is no open invitation for them.')
        record(db, me['id'], me['name'], 'group_invite_withdrawn', group_id, person=str(person_id))
    return {'ok': True}


@routes.post('/{group_id}/answer')
def answer(group_id: UUID, body: Answer, me=Depends(signed_in), db=Depends(database)):
    change = 'UPDATE ledger.group_members SET joined_at=now()' if body.join else 'DELETE FROM ledger.group_members'
    with as_person(db, me):
        if not db.execute(change + ' WHERE group_id=%s AND person_id=%s AND joined_at IS NULL RETURNING person_id', (group_id, me['id'])).fetchone():
            raise HTTPException(404, 'That invitation is no longer open.')
        record(db, me['id'], me['name'], 'group_joined' if body.join else 'group_declined', group_id)
    return {'ok': True}


@routes.post('/{group_id}/leave')
def leave(group_id: UUID, me=Depends(signed_in), db=Depends(database)):
    with as_person(db, me):
        kept = db.execute('SELECT ledger.leave_group(%s) AS n', (group_id,)).fetchone()['n']
        if kept is None:
            raise not_yours()
        record(db, me['id'], me['name'], 'group_left', group_id, categories_kept=kept)
    return {'kept': kept}
