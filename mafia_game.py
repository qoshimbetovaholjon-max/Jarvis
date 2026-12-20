"""Mafia o'yini mantiqi. Telegramga bog'liq emas: alohida sinash mumkin."""
import random
from dataclasses import dataclass, field
from typing import Optional

MAFIA, KOM, DOC, CIV = "mafia", "kom", "doc", "civ"

ROLES = {
    MAFIA: ("🕴", "Mafiya", "Har tuni bitta o'yinchini o'ldirasiz. Maqsad: shaharni egallash."),
    KOM: ("🕵️", "Komissar", "Har tuni bittasini tekshirasiz: u mafiyami yoki yo'q. Mafiyani toping!"),
    DOC: ("👨‍⚕️", "Shifokor", "Har tuni bittasini davolaysiz. Ketma-ket ikki tun bir odamni davolay olmaysiz."),
    CIV: ("👨‍🌾", "Tinch aholi", "Kunduzi muhokama qilib, mafiyani toping va ovoz bering."),
}


def role_plan(n: int) -> list:
    """n ta o'yinchi uchun rollar ro'yxati."""
    roles = [MAFIA] * max(1, n // 4)
    if n >= 5:
        roles.append(KOM)
    if n >= 6:
        roles.append(DOC)
    roles += [CIV] * (n - len(roles))
    return roles


@dataclass
class Player:
    uid: int
    name: str
    role: Optional[str] = None
    alive: bool = True


@dataclass
class Game:
    chat_id: int
    starter: int
    title: str = ""
    phase: str = "reg"  # reg | night | vote | over
    day: int = 0
    players: dict = field(default_factory=dict)
    mafia_votes: dict = field(default_factory=dict)
    kom_check: Optional[int] = None
    doc_save: Optional[int] = None
    last_saved: Optional[int] = None
    votes: dict = field(default_factory=dict)

    # ----- ro'yxat -----
    def add(self, uid: int, name: str) -> bool:
        if uid in self.players or self.phase != "reg":
            return False
        self.players[uid] = Player(uid, name)
        return True

    def assign_roles(self, rng=random):
        roles = role_plan(len(self.players))
        rng.shuffle(roles)
        for p, r in zip(self.players.values(), roles):
            p.role = r
            p.alive = True

    # ----- holat -----
    def alive(self) -> list:
        return [p for p in self.players.values() if p.alive]

    def alive_ids(self) -> list:
        return [p.uid for p in self.alive()]

    def count(self, role: str) -> int:
        return sum(1 for p in self.alive() if p.role == role)

    # ----- tun -----
    def start_night(self):
        self.phase = "night"
        self.day += 1
        self.mafia_votes = {}
        self.kom_check = None
        self.doc_save = None

    def night_actors(self) -> list:
        return [p for p in self.alive() if p.role in (MAFIA, KOM, DOC)]

    def night_action(self, uid: int, target: int):
        """(True, rol) yoki (False, sabab)."""
        p = self.players.get(uid)
        if self.phase != "night" or not p or not p.alive or p.role == CIV:
            return False, "no"
        t = self.players.get(target)
        if not t or not t.alive:
            return False, "bad"
        if p.role == MAFIA:
            if uid in self.mafia_votes:
                return False, "done"
            if t.role == MAFIA:
                return False, "bad"
            self.mafia_votes[uid] = target
        elif p.role == KOM:
            if self.kom_check is not None:
                return False, "done"
            if target == uid:
                return False, "bad"
            self.kom_check = target
        elif p.role == DOC:
            if self.doc_save is not None:
                return False, "done"
            if target == self.last_saved:
                return False, "repeat"
            self.doc_save = target
        return True, p.role

    def night_done(self) -> bool:
        for p in self.night_actors():
            if p.role == MAFIA and p.uid not in self.mafia_votes:
                return False
            if p.role == KOM and self.kom_check is None:
                return False
            if p.role == DOC and self.doc_save is None:
                return False
        return True

    def resolve_night(self, rng=random) -> dict:
        victim = None
        if self.mafia_votes:
            counts = {}
            for t in self.mafia_votes.values():
                counts[t] = counts.get(t, 0) + 1
            top = max(counts.values())
            victim = rng.choice([t for t, c in counts.items() if c == top])
        saved = victim is not None and victim == self.doc_save
        killed = victim if (victim is not None and not saved) else None
        if killed is not None:
            self.players[killed].alive = False
        check = None
        if self.kom_check is not None:
            check = (self.kom_check, self.players[self.kom_check].role == MAFIA)
        self.last_saved = self.doc_save
        return {"victim": victim, "killed": killed, "saved": saved, "check": check}

    # ----- kunduzgi ovoz -----
    def start_vote(self):
        self.phase = "vote"
        self.votes = {}

    def vote(self, voter: int, target: int) -> bool:
        """target=0: hech kimga. O'ziga ovoz berib bo'lmaydi."""
        p = self.players.get(voter)
        if self.phase != "vote" or not p or not p.alive:
            return False
        if target != 0:
            t = self.players.get(target)
            if not t or not t.alive or target == voter:
                return False
        self.votes[voter] = target
        return True

    def vote_done(self) -> bool:
        return all(p.uid in self.votes for p in self.alive())

    def vote_counts(self) -> dict:
        counts = {}
        for t in self.votes.values():
            if t:
                counts[t] = counts.get(t, 0) + 1
        return counts

    def tally(self) -> Optional[int]:
        """Eng ko'p ovoz olgan yagona o'yinchi, aks holda None (durang yoki ovoz yo'q)."""
        counts = self.vote_counts()
        if not counts:
            return None
        top = max(counts.values())
        winners = [t for t, c in counts.items() if c == top]
        return winners[0] if len(winners) == 1 else None

    def execute(self, uid: int):
        self.players[uid].alive = False

    # ----- g'alaba -----
    def check_win(self) -> Optional[str]:
        mafia = self.count(MAFIA)
        others = len(self.alive()) - mafia
        if mafia == 0:
            return "town"
        if mafia >= others:
            return "mafia"
        return None
