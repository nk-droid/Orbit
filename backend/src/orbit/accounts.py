"""Firebase identity verification for Orbit's shared application APIs."""

from functools import lru_cache
from functools import partial
import json
import os
from pathlib import Path
import threading
import time
from typing import Annotated

import cachecontrol
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from google.auth import exceptions, jwt
from google.auth.transport.requests import Request
from google.oauth2 import id_token
from pydantic import BaseModel
import requests

bearer = HTTPBearer(auto_error=False)
_local = threading.local()


@lru_cache
def project_id() -> str:
    configured = os.getenv("ORBIT_FIREBASE_PROJECT_ID")
    if configured:
        return configured
    mapping = Path(__file__).resolve().parents[3] / "shared/config/apps.json"
    return json.loads(mapping.read_text())["projectId"]


def verification_request():
    # Honor Google's certificate Cache-Control without sharing mutable HTTP
    # sessions between FastAPI worker threads. No service-account key is needed.
    if not hasattr(_local, "request"):
        session = cachecontrol.CacheControl(requests.Session())
        _local.request = partial(Request(session=session), timeout=10)
    return _local.request


class Account(BaseModel):
    uid: str
    email: str
    displayName: str | None = None
    emailVerified: bool


def current_account(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Account:
    unauthorized = HTTPException(401, "Sign in to Orbit again.", headers={"WWW-Authenticate": "Bearer"})
    if credentials is None or len(credentials.credentials) > 16_384:
        raise unauthorized
    try:
        header = jwt.decode_header(credentials.credentials)
        if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
            raise ValueError("Unexpected token header")
        claims = id_token.verify_firebase_token(
            credentials.credentials, verification_request(), audience=project_id(),
        )
        uid = claims.get("sub")
        auth_time = claims.get("auth_time")
        if (
            claims.get("iss") != f"https://securetoken.google.com/{project_id()}"
            or not isinstance(uid, str) or not 1 <= len(uid) <= 128
            or type(auth_time) is not int or not 0 <= auth_time <= time.time()
        ):
            raise ValueError("Unexpected Firebase identity claims")
    except (exceptions.TransportError, requests.RequestException) as error:
        raise HTTPException(503, "Account verification is temporarily unavailable. Try again.") from error
    except (ValueError, exceptions.GoogleAuthError) as error:
        raise unauthorized from error
    if claims.get("email_verified") is not True or not isinstance(claims.get("email"), str):
        raise HTTPException(403, "Verify your email before using Orbit.")
    return Account(uid=uid, email=claims["email"], displayName=claims.get("name"), emailVerified=True)
