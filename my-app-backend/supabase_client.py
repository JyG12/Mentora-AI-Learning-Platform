"""Supabase client configuration for the Flask backend."""

import os

from supabase import Client, create_client


def _url() -> str:
    url = os.environ.get("NEXT_PUBLIC_SUPABASE_URL")
    if not url:
        raise RuntimeError("NEXT_PUBLIC_SUPABASE_URL must be configured")
    return url


def get_supabase() -> Client:
    """Client with the publishable key: subject to Row Level Security."""
    supabase_key = os.environ.get("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY")
    if not supabase_key:
        raise RuntimeError("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY must be configured")
    return create_client(_url(), supabase_key)


def get_supabase_admin() -> Client:
    """Client with the secret key: bypasses Row Level Security.

    Auth is Auth0, so Supabase never knows who the caller is; the backend
    verifies the Auth0 token itself and enforces ownership in its queries.
    Server-side only, never expose this key to the browser."""
    supabase_key = os.environ.get("SUPABASE_SECRET_KEY")
    if not supabase_key:
        raise RuntimeError("SUPABASE_SECRET_KEY must be configured")
    return create_client(_url(), supabase_key)
