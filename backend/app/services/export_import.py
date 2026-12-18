from __future__ import annotations

import hashlib
import io
import json
import uuid
import zipfile
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from anyio import to_thread
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.attachment import ConversationAttachment
from app.models.chat import (
    CONVERSATION_MODE_FLOW,
    Conversation,
    ConversationBranch,
    FlowNote,
    Message,
    MessageRole,
)
from app.models.project import Project
from app.models.provider_profile import ProviderProfile
from app.models.user import User
from app.models.workspace import WorkspaceFile
from app.schemas.export_import import ImportReport
from app.services.errors import ValidationError

FORMAT_VERSION = 1
MANIFEST_NAME = "manifest.json"
PROJECTS_NAME = "projects.json"
CONVERSATIONS_NAME = "conversations.json"
MESSAGES_NAME = "messages.jsonl"
BRANCHES_NAME = "branches.json"
FLOW_NOTES_NAME = "flow_notes.json"
PROFILES_NAME = "provider_profiles.json"
ATTACHMENTS_NAME = "attachments.json"
CHECKSUMS_NAME = "checksums.json"
FILES_PREFIX = "files/"

# Guard against a malformed archive unpacking unbounded data.
_MAX_JSON_RECORDS = 5_000_000


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _serialize_datetime(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _deserialize_datetime(value: object) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _clean_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    cleaned: list[str] = []
    for item in value:
        if item is None:
            continue
        text = str(item).strip()
        if text and text not in cleaned:
            cleaned.append(text)
    return cleaned


def _clean_dict(value: object) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    cleaned: dict[str, str] = {}
    for key, item in value.items():
        if item is not None:
            cleaned[str(key)] = str(item)
    return cleaned


def _clean_prices(value: object) -> dict[str, list[float]]:
    if not isinstance(value, dict):
        return {}
    cleaned: dict[str, list[float]] = {}
    for key, pair in value.items():
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            continue
        try:
            cleaned[str(key)] = [float(pair[0]), float(pair[1])]
        except (TypeError, ValueError):
            continue
    return cleaned


def _profile_payload(profile: ProviderProfile) -> dict:
    """Public safe representation: key material is deliberately excluded."""
    return {
        "id": str(profile.id),
        "name": profile.name,
        "kind": profile.kind,
        "base_url": profile.base_url,
        "models": list(profile.models),
        "model_providers": dict(profile.model_providers or {}),
        "default_model": profile.default_model,
        "prices": dict(profile.prices or {}),
        "enabled": profile.enabled,
        "created_at": _serialize_datetime(profile.created_at),
        "updated_at": _serialize_datetime(profile.updated_at),
    }


def _project_payload(project: Project) -> dict:
    return {
        "id": str(project.id),
        "name": project.name,
        "description": project.description,
        "color": project.color,
        "mode": project.mode,
        "is_system": project.is_system,
        "preset_key": project.preset_key,
        "default_agent_key": project.default_agent_key,
        "agent_keys": list(project.agent_keys),
        "agent_models": dict(project.agent_models or {}),
        "provider_profile_id": (
            str(project.provider_profile_id) if project.provider_profile_id else None
        ),
        "created_at": _serialize_datetime(project.created_at),
        "updated_at": _serialize_datetime(project.updated_at),
    }


def _conversation_payload(conversation: Conversation) -> dict:
    # The composed system prompt embeds hidden base instructions and base role
    # prompts; it must never be exported. Only a plain assistant chat with no
    # preset and no project exports the user's own prompt.
    if conversation.preset_key is not None or conversation.project_id is not None:
        exported_prompt: str | None = None
    else:
        exported_prompt = conversation.system_prompt
    return {
        "id": str(conversation.id),
        "title": conversation.title,
        "mode": conversation.mode,
        "model": conversation.model,
        "system_prompt": exported_prompt,
        "summary": conversation.summary,
        "project_id": str(conversation.project_id) if conversation.project_id else None,
        "agent_key": conversation.agent_key,
        "preset_key": conversation.preset_key,
        "provider_profile_id": (
            str(conversation.provider_profile_id) if conversation.provider_profile_id else None
        ),
        "pinned": conversation.pinned,
        "archived": conversation.archived,
        "created_at": _serialize_datetime(conversation.created_at),
        "updated_at": _serialize_datetime(conversation.updated_at),
    }


def _message_payload(message: Message) -> dict:
    return {
        "id": str(message.id),
        "conversation_id": str(message.conversation_id),
        "branch_id": str(message.branch_id) if message.branch_id else None,
        "sequence": message.sequence,
        "role": message.role.value,
        "content": message.content,
        "model": message.model,
        "input_tokens": message.input_tokens,
        "output_tokens": message.output_tokens,
        "cost_rub": float(message.cost_rub),
        "created_at": _serialize_datetime(message.created_at),
    }


def _branch_payload(branch: ConversationBranch) -> dict:
    return {
        "id": str(branch.id),
        "conversation_id": str(branch.conversation_id),
        "parent_message_id": str(branch.parent_message_id),
        "title": branch.title,
        "created_at": _serialize_datetime(branch.created_at),
        "updated_at": _serialize_datetime(branch.updated_at),
    }


def _note_payload(note: FlowNote) -> dict:
    return {
        "id": str(note.id),
        "conversation_id": str(note.conversation_id),
        "content": note.content,
        "created_at": _serialize_datetime(note.created_at),
    }


def _attachment_payload(attachment: ConversationAttachment) -> dict:
    return {
        "id": str(attachment.id),
        "conversation_id": str(attachment.conversation_id),
        "file_id": str(attachment.file_id),
        "created_at": _serialize_datetime(attachment.created_at),
    }


def _file_path(
    settings: Settings, user_id: uuid.UUID, project_id: uuid.UUID, file_id: uuid.UUID
) -> Path:
    # Mirrors app.services.workspace storage layout: <dir>/<user>/<project>/<file>.
    return Path(settings.workspace_dir) / str(user_id) / str(project_id) / str(file_id)


def _file_payload(row: WorkspaceFile, project_id: uuid.UUID) -> dict:
    return {
        "id": str(row.id),
        "project_id": str(project_id),
        "path": row.path,
        "name": row.name,
        "mime": row.mime,
        "version": row.version,
        "file_group_id": str(row.file_group_id),
        "replaces_id": str(row.replaces_id) if row.replaces_id else None,
        "created_at": _serialize_datetime(row.created_at),
        "updated_at": _serialize_datetime(row.updated_at),
    }


def _write_json(archive: zipfile.ZipFile, name: str, value: object) -> None:
    archive.writestr(name, json.dumps(value, ensure_ascii=False, indent=2))


async def build_export_zip(session: AsyncSession, user: User, settings: Settings) -> io.BytesIO:
    """Assemble a .synchro archive of all the user's data (no API keys)."""
    projects = list(
        await session.scalars(
            select(Project).where(Project.user_id == user.id).order_by(Project.created_at.asc())
        )
    )
    conversations = list(
        await session.scalars(
            select(Conversation)
            .where(Conversation.user_id == user.id)
            .order_by(Conversation.created_at.asc())
        )
    )
    conversation_ids = [conversation.id for conversation in conversations]
    branches = list(
        await session.scalars(
            select(ConversationBranch)
            .where(ConversationBranch.user_id == user.id)
            .order_by(ConversationBranch.created_at.asc())
        )
    )
    notes = list(
        await session.scalars(
            select(FlowNote).where(FlowNote.user_id == user.id).order_by(FlowNote.created_at.asc())
        )
    )
    profiles = list(
        await session.scalars(
            select(ProviderProfile)
            .where(ProviderProfile.user_id == user.id)
            .order_by(ProviderProfile.created_at.asc())
        )
    )
    files = list(
        await session.scalars(
            select(WorkspaceFile)
            .where(WorkspaceFile.user_id == user.id)
            .order_by(
                WorkspaceFile.path.asc(),
                WorkspaceFile.version.asc(),
                WorkspaceFile.created_at.asc(),
            )
        )
    )
    attachments = list(
        await session.scalars(
            select(ConversationAttachment)
            .where(ConversationAttachment.user_id == user.id)
            .order_by(ConversationAttachment.created_at.asc())
        )
    )
    messages: list[Message] = []
    if conversation_ids:
        messages = list(
            await session.scalars(
                select(Message)
                .where(Message.conversation_id.in_(conversation_ids))
                .order_by(
                    Message.conversation_id.asc(),
                    Message.branch_id.asc(),
                    Message.sequence.asc(),
                )
            )
        )

    counts = {
        "projects": len(projects),
        "conversations": len(conversations),
        "messages": len(messages),
        "branches": len(branches),
        "flow_notes": len(notes),
        "files": len(files),
        "provider_profiles": len(profiles),
        "attachments": len(attachments),
    }
    manifest = {
        "format_version": FORMAT_VERSION,
        "exported_at": _now_iso(),
        "counts": counts,
    }

    buffer = io.BytesIO()
    file_checksums: dict[str, str] = {}
    file_metadata: dict[str, dict] = {}
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        _write_json(archive, MANIFEST_NAME, manifest)
        _write_json(archive, PROJECTS_NAME, [_project_payload(p) for p in projects])
        _write_json(archive, CONVERSATIONS_NAME, [_conversation_payload(c) for c in conversations])
        # messages.jsonl is a stream of NDJSON records, one JSON object per line;
        # it must be written raw so each line stands alone for the importer.
        archive.writestr(
            MESSAGES_NAME,
            "\n".join(json.dumps(_message_payload(m), ensure_ascii=False) for m in messages),
        )
        _write_json(archive, BRANCHES_NAME, [_branch_payload(b) for b in branches])
        _write_json(archive, FLOW_NOTES_NAME, [_note_payload(n) for n in notes])
        _write_json(archive, PROFILES_NAME, [_profile_payload(p) for p in profiles])
        _write_json(archive, ATTACHMENTS_NAME, [_attachment_payload(a) for a in attachments])

        project_for_file = {project.id: project for project in projects}
        for file_row in files:
            project = project_for_file.get(file_row.project_id)
            if project is None:
                continue
            disk_path = _file_path(settings, file_row.user_id, file_row.project_id, file_row.id)
            try:
                data = await to_thread.run_sync(disk_path.read_bytes)
            except OSError:
                continue
            archive.writestr(f"{FILES_PREFIX}{file_row.id}", data)
            file_checksums[str(file_row.id)] = hashlib.sha256(data).hexdigest()
            file_metadata[str(file_row.id)] = _file_payload(file_row, project.id)

        # checksums.json carries each file's sha256 plus the workspace file
        # metadata (project/path/mime) the importer needs to rebuild storage.
        # The top-level archive composition stays identical to the frozen
        # contract; metadata is embedded to make round-trip restore possible.
        _write_json(archive, CHECKSUMS_NAME, {"files": file_checksums, "metadata": file_metadata})

    buffer.seek(0)
    return buffer


# --- import ---------------------------------------------------------------


def _importable_entries(archive: zipfile.ZipFile, name: str, what: str) -> list[dict]:
    if name not in archive.namelist():
        return []
    try:
        data = json.loads(archive.read(name).decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValidationError(f"{what} is malformed in the archive") from exc
    if not isinstance(data, list):
        raise ValidationError(f"{what} must be a list in the archive")
    if len(data) > _MAX_JSON_RECORDS:
        raise ValidationError(f"{what} has too many entries")
    return data


def _mapped(mapping: dict[str, uuid.UUID], value: object) -> uuid.UUID | None:
    if not value:
        return None
    return mapping.get(str(value))


def _build_message(
    message_id: uuid.UUID,
    conversation_id: uuid.UUID | None,
    message: dict,
    *,
    branch_id: uuid.UUID | None,
    created_datetime: datetime | None,
    max_message_chars: int,
) -> Message:
    role_raw = message.get("role")
    role = MessageRole.assistant if role_raw == "assistant" else MessageRole.user
    content = str(message.get("content") or "")
    if len(content) > max_message_chars:
        content = content[:max_message_chars]
    return Message(
        id=message_id,
        conversation_id=conversation_id,
        sequence=int(message.get("sequence") or 0),
        role=role,
        content=content,
        model=message.get("model"),
        input_tokens=int(message.get("input_tokens") or 0),
        output_tokens=int(message.get("output_tokens") or 0),
        cost_rub=Decimal(str(message.get("cost_rub") or 0)),
        branch_id=branch_id,
        created_at=created_datetime,
    )


async def import_archive(
    session: AsyncSession,
    user: User,
    settings: Settings,
    archive_bytes: bytes,
    mode: str | None,
) -> ImportReport:
    """Restore a .synchro archive into ``user``, creating brand-new entities.

    Foreign keys are rebuilt through old->new id maps. API keys are never
    imported: provider profiles are recreated disabled and projects/chats lose
    their provider binding. Files that fail their checksum or a size limit are
    skipped (their bytes are not written and their attachments are dropped),
    while a structural or manifest error aborts the whole import with 422.
    ``mode`` is accepted for API compatibility; a .synchro archive always merges
    into the target account by creating fresh entities.
    """
    report = ImportReport()
    try:
        archive = zipfile.ZipFile(io.BytesIO(archive_bytes))
    except (zipfile.BadZipFile, OSError, ValueError, RuntimeError) as exc:
        raise ValidationError("not a valid .synchro archive") from exc

    try:
        manifest_raw = archive.read(MANIFEST_NAME)
    except KeyError as exc:
        raise ValidationError("archive is missing manifest.json") from exc
    try:
        manifest = json.loads(manifest_raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValidationError("manifest.json is malformed") from exc
    if not isinstance(manifest, dict):
        raise ValidationError("manifest.json must be an object")
    if manifest.get("format_version") != FORMAT_VERSION:
        raise ValidationError(f"unsupported format_version, expected {FORMAT_VERSION}")

    profiles_data = _importable_entries(archive, PROFILES_NAME, "provider_profiles")
    projects_data = _importable_entries(archive, PROJECTS_NAME, "projects")
    conversations_data = _importable_entries(archive, CONVERSATIONS_NAME, "conversations")
    branches_data = _importable_entries(archive, BRANCHES_NAME, "branches")
    notes_data = _importable_entries(archive, FLOW_NOTES_NAME, "flow_notes")
    attachments_data = _importable_entries(archive, ATTACHMENTS_NAME, "attachments")

    project_map: dict[str, uuid.UUID] = {}
    conversation_map: dict[str, uuid.UUID] = {}
    branch_map: dict[str, uuid.UUID] = {}
    parent_message_map: dict[str, uuid.UUID] = {}
    file_map: dict[str, uuid.UUID] = {}

    # --- provider profiles (no key, always disabled) ----------------------
    for profile in profiles_data:
        session.add(
            ProviderProfile(
                user_id=user.id,
                name=str(profile.get("name") or "Imported provider")[:120],
                kind=str(profile.get("kind") or "openai_compatible")[:32],
                base_url=profile.get("base_url"),
                api_key_encrypted=None,
                api_key_hint=None,
                models=_clean_list(profile.get("models")),
                model_providers=_clean_dict(profile.get("model_providers")),
                default_model=str(profile.get("default_model") or "")[:120],
                prices=_clean_prices(profile.get("prices")),
                enabled=False,
                created_at=_deserialize_datetime(profile.get("created_at")),
                updated_at=_deserialize_datetime(profile.get("updated_at")),
            )
        )
    report.provider_profiles += len(profiles_data)
    await session.flush()

    # --- projects (never bound to a provider) -----------------------------
    for project in projects_data:
        new_id = uuid.uuid4()
        old_id = project.get("id")
        if old_id:
            project_map[str(old_id)] = new_id
        session.add(
            Project(
                id=new_id,
                user_id=user.id,
                name=str(project.get("name") or "Imported project")[:120],
                description=project.get("description") or None,
                color=project.get("color") or None,
                mode=str(project.get("mode") or "files")[:16],
                is_system=bool(project.get("is_system")),
                preset_key=str(project.get("preset_key") or "")[:64],
                default_agent_key=str(project.get("default_agent_key") or "")[:64],
                agent_keys=_clean_list(project.get("agent_keys")),
                agent_models=_clean_dict(project.get("agent_models")),
                provider_profile_id=None,
                created_at=_deserialize_datetime(project.get("created_at")),
                updated_at=_deserialize_datetime(project.get("updated_at")),
            )
        )
    report.projects += len(projects_data)
    await session.flush()

    # --- conversations -----------------------------------------------------
    for conversation in conversations_data:
        new_id = uuid.uuid4()
        old_id = conversation.get("id")
        if old_id:
            conversation_map[str(old_id)] = new_id
        old_project_id = conversation.get("project_id")
        project_id = _mapped(project_map, old_project_id)
        # Production of exports nulls the prompt for preset/project chats; guard
        # here too so a base/composed prompt can never be resurrected on import.
        if conversation.get("preset_key") or project_id is not None:
            imported_prompt: str | None = None
        else:
            imported_prompt = conversation.get("system_prompt") or None
        session.add(
            Conversation(
                id=new_id,
                user_id=user.id,
                project_id=project_id,
                mode=str(conversation.get("mode") or CONVERSATION_MODE_FLOW)[:16],
                title=str(conversation.get("title") or "Imported chat")[:200],
                model=str(conversation.get("model") or "")[:120],
                system_prompt=imported_prompt,
                summary=conversation.get("summary") or None,
                agent_key=conversation.get("agent_key"),
                preset_key=str(conversation.get("preset_key") or "")[:64],
                provider_profile_id=None,
                pinned=bool(conversation.get("pinned")),
                archived=bool(conversation.get("archived")),
                created_at=_deserialize_datetime(conversation.get("created_at")),
                updated_at=_deserialize_datetime(conversation.get("updated_at")),
            )
        )
    report.conversations += len(conversations_data)
    await session.flush()

    # --- messages -----------------------------------------------------------
    messages_data: list[dict] = []
    if MESSAGES_NAME in archive.namelist():
        try:
            raw = archive.read(MESSAGES_NAME).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValidationError("messages.jsonl is not valid UTF-8") from exc
        for index, line in enumerate(raw.splitlines()):
            stripped = line.strip()
            if not stripped:
                continue
            if index >= _MAX_JSON_RECORDS:
                raise ValidationError("messages.jsonl has too many entries")
            try:
                messages_data.append(json.loads(stripped))
            except ValueError as exc:
                raise ValidationError("messages.jsonl is malformed") from exc

    main_messages = [m for m in messages_data if not m.get("branch_id")]
    branch_messages = [m for m in messages_data if m.get("branch_id")]

    for message in main_messages:
        conversation_id = _mapped(conversation_map, message.get("conversation_id"))
        if not conversation_id:
            report.skipped.append(f"message {message.get('id')}: missing conversation")
            continue
        new_id = uuid.uuid4()
        old_id = message.get("id")
        if old_id:
            parent_message_map[str(old_id)] = new_id
        session.add(
            _build_message(
                new_id,
                conversation_id,
                message,
                branch_id=None,
                created_datetime=_deserialize_datetime(message.get("created_at")),
                max_message_chars=settings.max_message_chars,
            )
        )
        report.messages += 1
    await session.flush()

    # --- branches -----------------------------------------------------------
    for branch in branches_data:
        branch_id_ref = _mapped(parent_message_map, branch.get("parent_message_id"))
        conversation_id = _mapped(conversation_map, branch.get("conversation_id"))
        if not branch_id_ref or not conversation_id:
            report.skipped.append(f"branch {branch.get('id')}: missing conversation or parent")
            continue
        new_id = uuid.uuid4()
        old_id = branch.get("id")
        if old_id:
            branch_map[str(old_id)] = new_id
        session.add(
            ConversationBranch(
                id=new_id,
                conversation_id=conversation_id,
                parent_message_id=branch_id_ref,
                user_id=user.id,
                title=str(branch.get("title") or "Ветка")[:200],
                created_at=_deserialize_datetime(branch.get("created_at")),
                updated_at=_deserialize_datetime(branch.get("updated_at")),
            )
        )
        report.branches += 1
    await session.flush()

    # --- branch messages ----------------------------------------------------
    for message in branch_messages:
        conversation_id = _mapped(conversation_map, message.get("conversation_id"))
        branch_id = _mapped(branch_map, message.get("branch_id"))
        if not conversation_id or not branch_id:
            report.skipped.append(f"message {message.get('id')}: missing conversation or branch")
            continue
        session.add(
            _build_message(
                uuid.uuid4(),
                conversation_id,
                message,
                branch_id=branch_id,
                created_datetime=_deserialize_datetime(message.get("created_at")),
                max_message_chars=settings.max_message_chars,
            )
        )
        report.messages += 1
    await session.flush()

    # --- flow notes ---------------------------------------------------------
    for note in notes_data:
        conversation_id = _mapped(conversation_map, note.get("conversation_id"))
        if not conversation_id:
            report.skipped.append(f"flow note {note.get('id')}: missing conversation")
            continue
        session.add(
            FlowNote(
                user_id=user.id,
                conversation_id=conversation_id,
                content=str(note.get("content") or ""),
                created_at=_deserialize_datetime(note.get("created_at")),
                updated_at=_deserialize_datetime(note.get("updated_at")),
            )
        )
        report.flow_notes += 1

    # --- files ----------------------------------------------------------------
    checksums: dict = {}
    file_metadata: dict = {}
    if CHECKSUMS_NAME in archive.namelist():
        try:
            parsed = json.loads(archive.read(CHECKSUMS_NAME).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise ValidationError("checksums.json is malformed") from exc
        if isinstance(parsed, dict):
            files_part = parsed.get("files")
            if isinstance(files_part, dict):
                checksums = files_part
            metadata_part = parsed.get("metadata")
            if isinstance(metadata_part, dict):
                file_metadata = metadata_part

    project_sizes: dict[uuid.UUID, int] = {}
    file_group_map: dict[str, uuid.UUID] = {}

    for old_id, meta in file_metadata.items():
        if not isinstance(meta, dict):
            report.skipped.append(f"file {old_id}: malformed metadata")
            continue
        disk_name = f"{FILES_PREFIX}{old_id}"
        if disk_name not in archive.namelist():
            report.skipped.append(f"file {old_id}: bytes not found in archive")
            continue
        data = archive.read(disk_name)
        if not data:
            report.skipped.append(f"file {old_id}: empty file")
            continue
        project_id = _mapped(project_map, meta.get("project_id"))
        if not project_id:
            report.skipped.append(f"file {old_id}: missing project")
            continue
        actual_sha = hashlib.sha256(data).hexdigest()
        expected_sha = checksums.get(str(old_id))
        if expected_sha and actual_sha != expected_sha:
            report.skipped.append(f"file {old_id}: sha256 mismatch")
            continue
        if len(data) > settings.workspace_max_file_bytes:
            report.skipped.append(f"file {old_id}: exceeds per-file size limit")
            continue
        current_used = project_sizes.get(project_id, 0)
        if current_used + len(data) > settings.workspace_max_project_bytes:
            report.skipped.append(f"file {old_id}: exceeds project size limit")
            continue

        file_id = uuid.uuid4()
        file_map[str(old_id)] = file_id
        file_path = str(meta.get("path") or "")
        name = str(meta.get("name") or file_path.rsplit("/", 1)[-1] or "file")[:255]
        mime = str(meta.get("mime") or "application/octet-stream")[:128]
        try:
            version = max(1, int(meta.get("version") or 1))
        except (TypeError, ValueError):
            version = 1
        group_key = str(meta.get("file_group_id") or old_id)
        group_id = file_group_map.get(group_key)
        if group_id is None:
            group_id = file_id
            file_group_map[group_key] = group_id
        replaces_id = _mapped(file_map, meta.get("replaces_id"))
        storage_key = f"{user.id}/{project_id}/{file_id}"
        disk_path = _file_path(settings, user.id, project_id, file_id)
        disk_path.parent.mkdir(parents=True, exist_ok=True)
        await to_thread.run_sync(disk_path.write_bytes, data)
        session.add(
            WorkspaceFile(
                id=file_id,
                user_id=user.id,
                project_id=project_id,
                path=str(file_path)[:500],
                name=name,
                mime=mime,
                size_bytes=len(data),
                sha256=actual_sha,
                version=version,
                file_group_id=group_id,
                replaces_id=replaces_id,
                storage_key=storage_key,
                created_at=_deserialize_datetime(meta.get("created_at")),
                updated_at=_deserialize_datetime(meta.get("updated_at")),
            )
        )
        project_sizes[project_id] = current_used + len(data)
        report.files += 1
    await session.flush()

    # --- attachments -----------------------------------------------------------
    for attachment in attachments_data:
        conversation_id = _mapped(conversation_map, attachment.get("conversation_id"))
        file_id = _mapped(file_map, attachment.get("file_id"))
        if not conversation_id or not file_id:
            report.skipped.append(
                f"attachment {attachment.get('id')}: missing conversation or skipped file"
            )
            continue
        session.add(
            ConversationAttachment(
                conversation_id=conversation_id,
                file_id=file_id,
                user_id=user.id,
                created_at=_deserialize_datetime(attachment.get("created_at")),
            )
        )
        report.attachments += 1

    await session.commit()
    return report
