"""Shared fixtures for MCP tests. Reuses base conftest fixtures."""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from tests.conftest import db_session, seed_user, seed_project
