"""Permission policy tests."""

from app.core.permissions import _default_allowed
from app.models.permission import PermissionAction, PermissionResource
from app.models.team import MemberRole


def test_owner_role_allows_everything() -> None:
    assert _default_allowed(
        MemberRole.owner.value,
        PermissionResource.settings.value,
        PermissionAction.administer.value,
    )


def test_admin_cannot_administer_settings_by_default() -> None:
    assert not _default_allowed(
        MemberRole.admin.value,
        PermissionResource.settings.value,
        PermissionAction.administer.value,
    )


def test_member_can_edit_work_items_but_not_approvals() -> None:
    assert _default_allowed(
        MemberRole.member.value,
        PermissionResource.issues.value,
        PermissionAction.edit.value,
    )
    assert not _default_allowed(
        MemberRole.member.value,
        PermissionResource.approvals.value,
        PermissionAction.create.value,
    )


def test_viewer_is_read_only_outside_settings() -> None:
    assert _default_allowed(
        MemberRole.viewer.value,
        PermissionResource.requirements.value,
        PermissionAction.view.value,
    )
    assert not _default_allowed(
        MemberRole.viewer.value,
        PermissionResource.requirements.value,
        PermissionAction.edit.value,
    )
    assert not _default_allowed(
        MemberRole.viewer.value,
        PermissionResource.settings.value,
        PermissionAction.view.value,
    )
