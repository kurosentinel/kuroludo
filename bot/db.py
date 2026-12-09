from __future__ import annotations

import json
import time
from typing import Optional

from sqlalchemy import BigInteger, Boolean, Float, Integer, String, Text, case, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .config import settings


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(128), default="")
    username: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    coins: Mapped[int] = mapped_column(BigInteger, default=1000)
    xp: Mapped[int] = mapped_column(Integer, default=0)
    games: Mapped[int] = mapped_column(Integer, default=0)
    wins: Mapped[int] = mapped_column(Integer, default=0)
    elo: Mapped[int] = mapped_column(Integer, default=1000)
    streak: Mapped[int] = mapped_column(Integer, default=0)
    last_daily: Mapped[int] = mapped_column(Integer, default=-1)
    is_premium: Mapped[bool] = mapped_column(Boolean, default=False)
    banned: Mapped[bool] = mapped_column(Boolean, default=False)
    joined: Mapped[float] = mapped_column(Float, default=0.0)


class Snapshot(Base):
    __tablename__ = "snapshots"
    chat_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    data: Mapped[str] = mapped_column(Text)
    updated: Mapped[float] = mapped_column(Float, default=0.0)


class Payment(Base):
    __tablename__ = "payments"
    charge_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger)
    stars: Mapped[int] = mapped_column(Integer)
    coins: Mapped[int] = mapped_column(BigInteger)
    ts: Mapped[float] = mapped_column(Float)
    refunded: Mapped[bool] = mapped_column(Boolean, default=False)


class Match(Base):
    __tablename__ = "matches"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[float] = mapped_column(Float)
    chat_id: Mapped[int] = mapped_column(BigInteger)
    players: Mapped[str] = mapped_column(Text)
    winner: Mapped[int] = mapped_column(BigInteger)


def today_idx() -> int:
    return int((time.time() + 19800) // 86400)  # IST day number


class DB:
    def __init__(self, url: str | None = None):
        self.engine = create_async_engine(url or settings.database_url, pool_pre_ping=True)
        self.sm = async_sessionmaker(self.engine, expire_on_commit=False)

    async def init(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async def close(self) -> None:
        await self.engine.dispose()

    # ---------- users ----------
    async def touch(self, uid: int, name: str, username: Optional[str], premium: bool) -> User:
        async with self.sm() as s:
            u = await s.get(User, uid)
            if u is None:
                u = User(id=uid, name=name, username=username, coins=settings.start_coins,
                         is_premium=premium, joined=time.time())
                s.add(u)
            else:
                u.name, u.username, u.is_premium = name, username, premium
            await s.commit()
            return u

    async def get(self, uid: int) -> Optional[User]:
        async with self.sm() as s:
            return await s.get(User, uid)

    async def coins(self, uid: int) -> int:
        u = await self.get(uid)
        return u.coins if u else 0

    async def add_coins(self, uid: int, amount: int) -> None:
        async with self.sm() as s:
            await s.execute(update(User).where(User.id == uid).values(coins=User.coins + amount))
            await s.commit()

    async def charge(self, uid: int, amount: int) -> bool:
        async with self.sm() as s:
            r = await s.execute(
                update(User).where(User.id == uid, User.coins >= amount).values(coins=User.coins - amount))
            await s.commit()
            return r.rowcount == 1

    async def set_ban(self, uid: int, banned: bool) -> bool:
        async with self.sm() as s:
            r = await s.execute(update(User).where(User.id == uid).values(banned=banned))
            await s.commit()
            return r.rowcount == 1

    async def all_ids(self) -> list:
        async with self.sm() as s:
            return list((await s.execute(select(User.id).where(User.banned == False))).scalars())  # noqa: E712

    async def counts(self) -> dict:
        async with self.sm() as s:
            users = (await s.execute(select(func.count()).select_from(User))).scalar_one()
            prem = (await s.execute(select(func.count()).select_from(User).where(User.is_premium == True))).scalar_one()  # noqa: E712
            matches = (await s.execute(select(func.count()).select_from(Match))).scalar_one()
            stars = (await s.execute(select(func.coalesce(func.sum(Payment.stars), 0)).where(Payment.refunded == False))).scalar_one()  # noqa: E712
            return {"users": users, "premium": prem, "matches": matches, "stars": stars}

    async def top(self, by: str = "wins", n: int = 10) -> list:
        col = {"wins": User.wins, "elo": User.elo, "coins": User.coins}[by]
        async with self.sm() as s:
            q = select(User).where(User.games > 0 if by != "coins" else User.id != 0).order_by(col.desc()).limit(n)
            return list((await s.execute(q)).scalars())

    # ---------- daily ----------
    async def daily(self, uid: int) -> tuple:
        """-> (ok, amount, streak)"""
        async with self.sm() as s:
            u = await s.get(User, uid)
            day = today_idx()
            if u.last_daily == day:
                return False, 0, u.streak
            u.streak = u.streak + 1 if u.last_daily == day - 1 else 1
            amt = settings.daily_base + min(u.streak, 7) * 50
            if u.is_premium:
                amt = int(amt * 1.5)
            u.last_daily = day
            u.coins += amt
            await s.commit()
            return True, amt, u.streak

    # ---------- payments ----------
    async def record_payment(self, charge_id: str, uid: int, stars: int, coins: int) -> bool:
        async with self.sm() as s:
            if await s.get(Payment, charge_id):
                return False
            s.add(Payment(charge_id=charge_id, user_id=uid, stars=stars, coins=coins, ts=time.time()))
            await s.execute(update(User).where(User.id == uid).values(coins=User.coins + coins))
            await s.commit()
            return True

    async def mark_refunded(self, charge_id: str) -> Optional[Payment]:
        async with self.sm() as s:
            p = await s.get(Payment, charge_id)
            if not p or p.refunded:
                return None
            p.refunded = True
            await s.execute(update(User).where(User.id == p.user_id).values(
                coins=case((User.coins > p.coins, User.coins - p.coins), else_=0)))
            await s.commit()
            return p

    # ---------- snapshots ----------
    async def save_snapshot(self, chat_id: int, data: dict) -> None:
        async with self.sm() as s:
            row = await s.get(Snapshot, chat_id)
            payload = json.dumps(data)
            if row:
                row.data, row.updated = payload, time.time()
            else:
                s.add(Snapshot(chat_id=chat_id, data=payload, updated=time.time()))
            await s.commit()

    async def delete_snapshot(self, chat_id: int) -> None:
        async with self.sm() as s:
            row = await s.get(Snapshot, chat_id)
            if row:
                await s.delete(row)
                await s.commit()

    async def load_snapshots(self) -> list:
        async with self.sm() as s:
            rows = (await s.execute(select(Snapshot))).scalars().all()
            return [(r.chat_id, json.loads(r.data), r.updated) for r in rows]

    # ---------- results ----------
    async def record_result(self, game, payouts: dict) -> None:
        """game: engine.Game (finished). payouts: {uid: coins}."""
        humans = [p for p in game.players if p.user_id > 0 and not p.is_bot]
        async with self.sm() as s:
            ratings = {}
            for p in humans:
                u = await s.get(User, p.user_id)
                if u:
                    ratings[p.user_id] = u.elo
            avg = sum(ratings.values()) / len(ratings) if ratings else 1000
            for p in humans:
                u = await s.get(User, p.user_id)
                if not u:
                    continue
                win = p.rank == 1
                exp = 1 / (1 + 10 ** ((avg - u.elo) / 400))
                u.elo = max(100, u.elo + round(24 * ((1.0 if win else 0.0) - exp)))
                u.games += 1
                u.wins += 1 if win else 0
                gain = 40 if win else 10
                if u.is_premium:
                    gain = int(gain * 1.5)
                u.xp += gain
                u.coins += payouts.get(p.user_id, 0)
            winner = next((p.user_id for p in game.players if p.rank == 1), 0)
            s.add(Match(ts=time.time(), chat_id=game.chat_id, winner=winner,
                        players=json.dumps([[p.user_id, p.name, p.rank] for p in game.players])))
            await s.commit()
