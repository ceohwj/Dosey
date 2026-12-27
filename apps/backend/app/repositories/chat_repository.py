from collections.abc import Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy import and_, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from app.models.chat import (
    ChatCitation,
    ChatCitationClaimKind,
    ChatCitationVerdict,
    ChatGenerationStatus,
    ChatMessage,
    ChatRole,
    ChatSession,
    ChatSessionStatus,
)
from app.models.prescriptions import Prescription
from app.models.users import User
from app.repositories.profile_ownership import get_or_create_self_profile_id, owned_by_self


class ChatCitationPayload(Protocol):
    @property
    def claim_key(self) -> str: ...
    @property
    def claim_text(self) -> str: ...
    @property
    def claim_kind(self) -> str: ...
    @property
    def verdict(self) -> str: ...
    @property
    def source_code(self) -> str: ...
    @property
    def source_version(self) -> str: ...
    @property
    def locator(self) -> str: ...
    @property
    def display_order(self) -> int: ...
    @property
    def knowledge_chunk_id(self) -> UUID | None: ...
    @property
    def content_sha256(self) -> str | None: ...
    @property
    def cited_text(self) -> str | None: ...


class ChatRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_session(self, *, prescription: Prescription) -> ChatSession:
        chat_session = ChatSession(
            prescription_id=prescription.id,
            prescription_version_id=prescription.active_version_id,
            profile_id=prescription.profile_id,
        )
        self.session.add(chat_session)
        await self.session.flush()
        await self.session.refresh(chat_session, attribute_names=["created_at", "last_message_at"])
        return chat_session

    async def create_general_session(self, *, user: User) -> ChatSession:
        profile_id = await get_or_create_self_profile_id(
            self.session,
            user_id=user.id,
            display_name=user.name,
        )
        chat_session = ChatSession(
            prescription_id=None,
            prescription_version_id=None,
            profile_id=profile_id,
        )
        self.session.add(chat_session)
        await self.session.flush()
        await self.session.refresh(chat_session, attribute_names=["created_at", "last_message_at"])
        return chat_session

    async def get_latest_general_session_owned(self, *, user_id: UUID) -> ChatSession | None:
        result = await self.session.execute(
            select(ChatSession)
            .where(
                ChatSession.prescription_id.is_(None),
                ChatSession.prescription_version_id.is_(None),
                ChatSession.session_status == ChatSessionStatus.ACTIVE,
                owned_by_self(ChatSession.profile_id, user_id),
            )
            .order_by(ChatSession.last_message_at.desc(), ChatSession.created_at.desc(), ChatSession.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def get_session_owned(self, *, session_id: UUID, user_id: UUID) -> ChatSession | None:
        result = await self.session.execute(
            select(ChatSession)
            .options(selectinload(ChatSession.prescription).selectinload(Prescription.document))
            .where(
                ChatSession.id == session_id,
                owned_by_self(ChatSession.profile_id, user_id),
            )
        )
        return result.scalar_one_or_none()

    async def get_latest_session_for_prescription_owned(
        self,
        *,
        prescription_id: UUID,
        user_id: UUID,
    ) -> ChatSession | None:
        result = await self.session.execute(
            select(ChatSession)
            .join(Prescription, Prescription.id == ChatSession.prescription_id)
            .options(selectinload(ChatSession.prescription).selectinload(Prescription.document))
            .where(
                ChatSession.prescription_id == prescription_id,
                ChatSession.session_status == ChatSessionStatus.ACTIVE,
                ChatSession.prescription_version_id == Prescription.active_version_id,
                owned_by_self(ChatSession.profile_id, user_id),
            )
            .order_by(ChatSession.last_message_at.desc(), ChatSession.created_at.desc(), ChatSession.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def get_session_owned_for_update(self, *, session_id: UUID, user_id: UUID) -> ChatSession | None:
        result = await self.session.execute(
            select(ChatSession)
            .options(selectinload(ChatSession.prescription).selectinload(Prescription.document))
            .where(
                ChatSession.id == session_id,
                owned_by_self(ChatSession.profile_id, user_id),
            )
            .with_for_update(of=ChatSession)
        )
        return result.scalar_one_or_none()

    async def lock_if_current_version(self, *, chat_session: ChatSession) -> bool:
        if chat_session.prescription_id is None or chat_session.prescription_version_id is None:
            return True
        # 결과 저장 직전의 짧은 Prescription fencing도 무한 대기하지 않게 제한합니다.
        # SET LOCAL이므로 현재 transaction이 끝나면 자동으로 원복됩니다.
        await self.session.execute(text("SET LOCAL lock_timeout = '3s'"))
        current = await self.session.scalar(
            select(Prescription.id)
            .where(
                Prescription.id == chat_session.prescription_id,
                Prescription.active_version_id == chat_session.prescription_version_id,
            )
            .with_for_update(of=Prescription)
        )
        return current is not None

    async def get_message_owned(self, *, message_id: UUID, user_id: UUID) -> ChatMessage | None:
        result = await self.session.execute(
            select(ChatMessage)
            .options(selectinload(ChatMessage.session).selectinload(ChatSession.prescription))
            .join(ChatSession, ChatSession.id == ChatMessage.session_id)
            .where(
                ChatMessage.id == message_id,
                owned_by_self(ChatSession.profile_id, user_id),
            )
        )
        return result.scalar_one_or_none()

    async def list_messages(self, *, session: ChatSession) -> list[ChatMessage]:
        result = await self.session.execute(
            select(ChatMessage)
            .options(selectinload(ChatMessage.citations))
            .where(ChatMessage.session_id == session.id)
            .order_by(ChatMessage.message_seq)
        )
        return list(result.scalars().all())

    async def next_seq(self, *, session: ChatSession) -> int:
        result = await self.session.execute(
            select(ChatMessage).where(ChatMessage.session_id == session.id).order_by(ChatMessage.message_seq.desc())
        )
        last = result.scalars().first()
        return (last.message_seq + 1) if last else 1

    async def list_recent_completed_pairs(
        self,
        *,
        session: ChatSession,
        before_message_seq: int,
        candidate_limit: int,
    ) -> list[tuple[ChatMessage, ChatMessage]]:
        user_message = aliased(ChatMessage)
        assistant_message = aliased(ChatMessage)
        result = await self.session.execute(
            select(user_message, assistant_message)
            .join(
                assistant_message,
                and_(
                    assistant_message.session_id == user_message.session_id,
                    assistant_message.message_seq == user_message.message_seq + 1,
                ),
            )
            .where(
                user_message.session_id == session.id,
                user_message.role == ChatRole.USER,
                user_message.generation_status == ChatGenerationStatus.NOT_APPLICABLE,
                user_message.content.is_not(None),
                func.length(user_message.content) > 0,
                func.length(user_message.content) <= 2000,
                assistant_message.role == ChatRole.ASSISTANT,
                assistant_message.generation_status == ChatGenerationStatus.COMPLETED,
                assistant_message.content.is_not(None),
                func.length(assistant_message.content) > 0,
                func.length(assistant_message.content) <= 10_000,
                assistant_message.message_seq < before_message_seq,
            )
            .order_by(user_message.message_seq.desc())
            .limit(candidate_limit)
        )
        return [(row[0], row[1]) for row in result.all()]

    async def create_message(
        self,
        *,
        session: ChatSession,
        message_seq: int,
        role: ChatRole,
        content: str | None,
        generation_status: ChatGenerationStatus,
    ) -> ChatMessage:
        message = ChatMessage(
            session_id=session.id,
            message_seq=message_seq,
            role=role,
            content=content,
            generation_status=generation_status,
        )
        self.session.add(message)
        await self.session.flush()
        await self.session.refresh(message, attribute_names=["created_at"])
        return message

    async def mark_generating(self, message: ChatMessage) -> ChatMessage:
        message.generation_status = ChatGenerationStatus.GENERATING
        await self.session.flush()
        return message

    async def create_citations(
        self,
        *,
        message_id: UUID,
        citations: Sequence[ChatCitationPayload],
    ) -> list[ChatCitation]:
        ordered_citations = sorted(citations, key=lambda item: item.display_order)
        if not ordered_citations:
            return []
        rows = [
            ChatCitation(
                message_id=message_id,
                knowledge_chunk_id=item.knowledge_chunk_id,
                claim_key=item.claim_key,
                claim_text=item.claim_text,
                claim_kind=ChatCitationClaimKind(item.claim_kind),
                verdict=ChatCitationVerdict(item.verdict),
                source_code=item.source_code,
                source_version=item.source_version,
                locator=item.locator,
                content_sha256=item.content_sha256,
                cited_text=item.cited_text,
                display_order=item.display_order,
            )
            for item in ordered_citations
        ]
        self.session.add_all(rows)
        await self.session.flush()
        return rows

    async def mark_completed(
        self,
        message: ChatMessage,
        *,
        content: str,
        model_name: str,
        prompt_version: str,
        completed_at: datetime,
    ) -> ChatMessage:
        message.content = content
        message.model_name = model_name
        message.prompt_version = prompt_version
        message.generation_status = ChatGenerationStatus.COMPLETED
        message.completed_at = completed_at
        await self.session.flush()
        return message

    async def commit_failed_message_pair(
        self,
        message: ChatMessage,
        *,
        error_code: str,
        error_message: str,
        completed_at: datetime,
    ) -> ChatMessage:
        """Mark failure and commit the entire current pending transaction containing the message pair."""

        message.generation_status = ChatGenerationStatus.FAILED
        message.error_code = error_code
        message.error_message = error_message
        message.completed_at = completed_at
        message.content = None
        message.model_name = None
        message.prompt_version = None
        await self.session.commit()
        return message

    async def update_last_message_at(self, session: ChatSession, *, last_message_at: datetime) -> ChatSession:
        session.last_message_at = last_message_at
        await self.session.flush()
        return session
