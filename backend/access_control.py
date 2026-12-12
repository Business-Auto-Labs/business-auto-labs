"""Reusable role dependencies for state-changing workspace APIs."""
from fastapi import Depends

from crm_api import _current_user, _require_manager
from models import User


def manager_required(user: User = Depends(_current_user)) -> None:
    _require_manager(user)
