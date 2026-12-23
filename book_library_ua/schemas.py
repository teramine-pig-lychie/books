from typing import Optional
from pydantic import BaseModel

class UserCreate(BaseModel):
    login: str
    password: str

class UserResponse(BaseModel):
    id: int
    login: str

    class Config:
        from_attributes = True

class BookBase(BaseModel):
    title: str
    author: str
    year: Optional[int] = None
    book_image: Optional[str] = "default_book.svg"
    author_image: Optional[str] = "default_author.svg"

class BookCreate(BookBase):
    pass

class BookUpdate(BookBase):
    pass

class BookResponse(BookBase):
    id: int
    owner_id: int

    class Config:
        from_attributes = True
