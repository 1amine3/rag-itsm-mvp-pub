"""
Pydantic schemas for authentication requests and responses.
"""
from pydantic import BaseModel, Field, EmailStr, field_validator
from typing import Literal, Optional


class LoginRequest(BaseModel):
    email: str = Field(..., description="Email de l'utilisateur", example="admin@itsm.local")
    password: str = Field(..., description="Mot de passe", example="admin123")


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: "UserResponse"


class UserResponse(BaseModel):
    id: int
    username: str
    email: str
    role: str
    is_active: bool = True
    must_change_password: bool = False


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=50, description="Nom d'utilisateur")
    email: EmailStr = Field(..., description="Adresse email")
    password: str = Field(..., min_length=8, description="Mot de passe (min 8 caractères)")
    role: Literal["user", "admin"] = Field(default="user", description="Rôle: 'user' ou 'admin'")


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., description="Mot de passe actuel")
    new_password: str = Field(..., min_length=8, description="Nouveau mot de passe (min 8 caractères)")
