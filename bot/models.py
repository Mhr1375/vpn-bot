"""Database models for the Telegram VPN bot."""

from datetime import datetime
from enum import Enum
from typing import List, Optional

from sqlalchemy import BigInteger, DateTime, ForeignKey, String, Text, Integer, Boolean
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from .database import Base


class UserRole(str, Enum):
    """User role enumeration."""
    PENDING = "pending"
    SALES = "sales"
    ADMIN = "admin"
    BLOCKED = "blocked"


class TrafficQuota(str, Enum):
    """Traffic quota options."""
    GB_30 = "30GB"
    GB_50 = "50GB"
    GB_100 = "100GB"


class ValidityPeriod(str, Enum):
    """Validity period options."""
    WEEK = "1week"
    MONTH = "1month"


class User(Base):
    """User model for storing Telegram users."""
    
    __tablename__ = "users"
    
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)  # Telegram user ID
    username: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    first_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    last_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    role: Mapped[UserRole] = mapped_column(String(20), default=UserRole.PENDING)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    
    # Relationships
    access_keys: Mapped[List["AccessKey"]] = relationship("AccessKey", back_populates="owner", cascade="all, delete-orphan")
    
    def __repr__(self) -> str:
        return f"<User(id={self.id}, username={self.username}, role={self.role})>"


class Server(Base):
    """Outline VPN server model."""
    
    __tablename__ = "servers"
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    api_url: Mapped[str] = mapped_column(String(500), nullable=False, unique=True)
    cert_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    
    # Relationships
    access_keys: Mapped[List["AccessKey"]] = relationship("AccessKey", back_populates="server", cascade="all, delete-orphan")
    
    def __repr__(self) -> str:
        return f"<Server(id={self.id}, name={self.name}, active={self.is_active})>"


class AccessKey(Base):
    """VPN access key model."""
    
    __tablename__ = "access_keys"
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    outline_key_id: Mapped[int] = mapped_column(Integer, nullable=False)  # ID from Outline API
    owner_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"), nullable=False)
    server_id: Mapped[int] = mapped_column(Integer, ForeignKey("servers.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    access_url: Mapped[str] = mapped_column(Text, nullable=False)  # ss:// URL
    traffic_quota: Mapped[TrafficQuota] = mapped_column(String(10), nullable=False)
    validity_period: Mapped[ValidityPeriod] = mapped_column(String(10), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    disabled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    disabled_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    
    # Relationships
    owner: Mapped[User] = relationship("User", back_populates="access_keys")
    server: Mapped[Server] = relationship("Server", back_populates="access_keys")
    
    @property
    def is_active(self) -> bool:
        """Check if the access key is currently active."""
        return self.disabled_at is None and self.expires_at > datetime.utcnow()
    
    @property
    def is_expired(self) -> bool:
        """Check if the access key has expired."""
        return self.expires_at <= datetime.utcnow()
    
    def __repr__(self) -> str:
        return f"<AccessKey(id={self.id}, owner_id={self.owner_id}, server_id={self.server_id}, active={self.is_active})>"


class AuditLog(Base):
    """Audit log for tracking all user and admin actions."""
    
    __tablename__ = "audit_logs"
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)  # Who performed the action
    action: Mapped[str] = mapped_column(String(100), nullable=False)  # What action was performed
    target_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)  # Type of target (user, server, key)
    target_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)  # ID of the target
    details: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # Additional details in JSON or text
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    
    def __repr__(self) -> str:
        return f"<AuditLog(id={self.id}, user_id={self.user_id}, action={self.action})>" 