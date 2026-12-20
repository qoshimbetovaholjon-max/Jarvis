"""Mafia o'yini mantig'i (Telegram'siz, sinash oson)."""
import random
from collections import Counter

MAFIA, DOCTOR, DETECTIVE, CITIZEN = "mafia", "doctor", "detective", "citizen"
ROLE_TITLE = {MAFIA: "🔪 Mafia", DOCTOR: "💉 Doktor", DETECTIVE: "🔍 Komissar", CITIZEN: "🙂 Tinch aholi"}
MIN_PLAYERS = 4


def assign_roles(uids, rng=random):
    """Rollarni tasodifiy taqsimlaydi. Mafia ~ 1/4 qism, 5+ da doktor, 6+ da komissar."""
    uids = list(uids)
    if len(uids) < MIN_PLAYERS:
        raise ValueError(f"Kamida {MIN_PLAYERS} o'yinchi kerak")
    rng.shuffle(uids)
    n = len(uids)
    n_mafia = max(1, n // 4)
    roles = {}
    for i, u in enumerate(uids):
        if i < n_mafia:
            roles[u] = MAFIA
        elif i == n_mafia and n >= 5:
            roles[u] = DOCTOR
        elif i == n_mafia + 1 and n >= 6:
            roles[u] = DETECTIVE
        else:
            roles[u] = CITIZEN
    return roles


def tally(votes: dict):
    """votes: {ovoz_beruvchi: nishon}. Eng ko'p ovoz oluvchi, teng bo'lsa None."""
    if not votes:
        return None
    top = Counter(votes.values()).most_common()
    if len(top) > 1 and top[0][1] == top[1][1]:
        return None
    return top[0][0]


def night_result(kill, save):
    """Mafia nishoni doktor tomonidan saqlangan bo'lsa, hech kim o'lmaydi."""
    if kill is None or kill == save:
        return None
    return kill


def winner(alive_roles: dict):
    """'mafia', 'citizens' yoki None (o'yin davom etadi)."""
    mafia = sum(1 for r in alive_roles.values() if r == MAFIA)
    others = len(alive_roles) - mafia
    if mafia == 0:
        return "citizens"
    if mafia >= others:
        return "mafia"
    return None


class Game:
    def __init__(self, chat_id: int, host_id: int):
        self.chat_id = chat_id
        self.host_id = host_id
        self.phase = "lobby"          # lobby -> night -> day -> ended
        self.players = {}              # uid -> ism
        self.roles = {}                # uid -> rol
        self.alive = set()
        self.mafia_votes = {}          # mafia a'zosi -> nishon (tunda)
        self.doctor_pick = None
        self.detective_pick = None
        self.day_votes = {}            # ovoz beruvchi -> nishon (kunduz)
        self.lobby_msg_id = None
        self.started = None            # asyncio.Event, handlers tomonidan o'rnatiladi
        self.cancelled = False

    def add_player(self, uid, name) -> bool:
        if self.phase != "lobby" or uid in self.players:
            return False
        self.players[uid] = name
        return True

    def begin(self):
        self.roles = assign_roles(self.players.keys())
        self.alive = set(self.players.keys())
        self.phase = "night"

    def reset_night(self):
        self.mafia_votes = {}
        self.doctor_pick = None
        self.detective_pick = None

    def alive_roles(self):
        return {u: self.roles[u] for u in self.alive}

    def role_of_alive(self, uid, role):
        return uid in self.alive and self.roles.get(uid) == role

    def resolve_night(self):
        """Tun natijasi: o'lgan kishi (yoki None) va komissar tekshiruvi."""
        kill = tally(self.mafia_votes)
        dead = night_result(kill, self.doctor_pick)
        if dead is not None:
            self.alive.discard(dead)
        check = None
        if self.detective_pick is not None:
            check = (self.detective_pick, self.roles.get(self.detective_pick))
        return dead, check

    def resolve_day(self):
        target = tally(self.day_votes)
        self.day_votes = {}
        if target is not None:
            self.alive.discard(target)
        return target
