"""Who is asking. Every request runs as one person, and the database enforces what they see."""
from contextlib import contextmanager

from fastapi import Depends, HTTPException, Request

from . import auth
from .database import acting_as, connect

COOKIE = 'tabby_session'


def database():
    with connect() as db:
        yield db


def signed_in(request: Request, db=Depends(database)):
    person = auth.person_for(db, request.cookies.get(COOKIE))
    if not person:
        raise HTTPException(401, 'Please sign in.')
    return person


@contextmanager
def as_person(db, person):
    with acting_as(db, person['id']):
        yield db
