"""
Official FIDE Swiss System (C.04.3 Dutch System) Pairing Engine & Tiebreak Calculator.

Implements FIDE Handbook C.04.1 (Basic Rules for Swiss Systems) and C.04.3 (FIDE Dutch System):
- Seeding by Rating (desc), FIDE Title (desc), Name (asc)
- Color preference classification (Absolute, Strong, Mild, None)
- Absolute criteria:
  * C.1: No two players meet more than once in played games
  * C.2: No player receives more than one pairing-allocated bye (or forfeit win bye)
  * C.3: No player gets the same color 3 times in a row, nor |W - B| > 2
- Scorebracket grouping with Dutch S1/S2 splitting, lexicographic transpositions,
  exchanges, downfloaters, and cross-bracket backtracking
- FIDE Art. 5.2 color allocation (including 5.2.3 color history walkback & Round 1 alternating rule)
- FIDE Board Ordering and Tiebreaks (Points, Buchholz Cut 1, Buchholz, Sonneborn-Berger, Wins, Black Wins)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations, permutations
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple


TITLE_PRIORITY = {
    "GM": 8,
    "IM": 7,
    "WGM": 6,
    "FM": 5,
    "WIM": 4,
    "CM": 3,
    "WFM": 2,
    "WCM": 1,
}

PLAYED_RESULTS = {"1-0", "0-1", "1/2-1/2"}
BYE_RESULTS = {"BYE", "HALF_BYE", "ZERO_BYE"}
FORFEIT_RESULTS = {"1-0F", "0-1F", "0-0F"}

PREF_NONE = 0
PREF_MILD = 1
PREF_STRONG = 2
PREF_ABSOLUTE = 3


class PairingError(ValueError):
    """Raised when a valid FIDE pairing cannot be constructed."""


@dataclass
class PlayerRecord:
    id: int
    name: str
    roll_no: str = ""
    chess_username: str = ""
    rating: int = 0
    title: str = ""
    seed_no: int = 0
    is_active: bool = True


@dataclass
class PlayerState:
    player: PlayerRecord
    score: float = 0.0
    played_opponents: Set[int] = field(default_factory=set)
    color_history: List[str] = field(default_factory=list)  # Only played games ('W' or 'B')
    had_pab: bool = False  # Received pairing-allocated bye or unplayed full-point forfeit win
    float_history: List[str] = field(default_factory=list)  # 'D', 'U', or '-' per round

    @property
    def id(self) -> int:
        return self.player.id

    @property
    def seed_no(self) -> int:
        return self.player.seed_no

    @property
    def color_diff(self) -> int:
        whites = sum(1 for c in self.color_history if c == "W")
        blacks = len(self.color_history) - whites
        return whites - blacks

    @property
    def last_float(self) -> str:
        return self.float_history[-1] if self.float_history else "-"

    @property
    def prev_float(self) -> str:
        return self.float_history[-2] if len(self.float_history) >= 2 else "-"


@dataclass(frozen=True)
class PlannedBoard:
    board_number: int
    white_player_id: int
    black_player_id: Optional[int]
    result: str = "*"
    is_bye: bool = False


def normalize_title(title: Optional[str]) -> str:
    cleaned = (title or "").strip().upper()
    return cleaned if cleaned in TITLE_PRIORITY else ""


def seed_players(players: Sequence[PlayerRecord]) -> List[PlayerRecord]:
    """Sort players per FIDE C.04.2/C.04.3 initial ranking and assign seed_no 1..N."""
    ordered = sorted(
        players,
        key=lambda p: (
            -(int(p.rating or 0)),
            -TITLE_PRIORITY.get(normalize_title(p.title), 0),
            (p.name or "").strip().lower(),
            p.id,
        ),
    )
    seeded: List[PlayerRecord] = []
    for idx, p in enumerate(ordered, start=1):
        seeded.append(
            PlayerRecord(
                id=p.id,
                name=p.name,
                roll_no=p.roll_no,
                chess_username=p.chess_username,
                rating=int(p.rating or 0),
                title=normalize_title(p.title),
                seed_no=idx,
                is_active=p.is_active,
            )
        )
    return seeded


def compute_player_states(
    players: Sequence[PlayerRecord],
    historical_pairings: Sequence[dict],
) -> Dict[int, PlayerState]:
    """Build per-player cumulative scores, played opponents, color histories, and float histories."""
    states: Dict[int, PlayerState] = {p.id: PlayerState(player=p) for p in players}

    # Group pairings by round_number ascending
    rounds_map: Dict[int, List[dict]] = {}
    for row in historical_pairings:
        r_num = int(row["round_number"])
        rounds_map.setdefault(r_num, []).append(row)

    for r_num in sorted(rounds_map.keys()):
        round_rows = rounds_map[r_num]
        # Snapshot scores entering this round to detect downfloats/upfloats
        pre_round_scores = {pid: st.score for pid, st in states.items()}
        round_floats: Dict[int, str] = {}

        for row in round_rows:
            w_id = row["white_player_id"]
            b_id = row.get("black_player_id")
            res = (row.get("result") or "*").strip()
            is_bye = bool(row.get("is_bye")) or b_id is None

            if is_bye:
                if w_id in states:
                    if res == "BYE":
                        states[w_id].score += 1.0
                        states[w_id].had_pab = True
                    elif res == "HALF_BYE":
                        states[w_id].score += 0.5
                    elif res == "ZERO_BYE":
                        pass
                continue

            if w_id in states and b_id in states:
                w_score_before = pre_round_scores[w_id]
                b_score_before = pre_round_scores[b_id]
                if w_score_before > b_score_before:
                    round_floats[w_id] = "D"
                    round_floats[b_id] = "U"
                elif b_score_before > w_score_before:
                    round_floats[b_id] = "D"
                    round_floats[w_id] = "U"

            if res == "1-0":
                if w_id in states:
                    states[w_id].score += 1.0
                    states[w_id].color_history.append("W")
                    if b_id is not None:
                        states[w_id].played_opponents.add(b_id)
                if b_id in states:
                    states[b_id].color_history.append("B")
                    states[b_id].played_opponents.add(w_id)
            elif res == "0-1":
                if w_id in states:
                    states[w_id].color_history.append("W")
                    if b_id is not None:
                        states[w_id].played_opponents.add(b_id)
                if b_id in states:
                    states[b_id].score += 1.0
                    states[b_id].color_history.append("B")
                    states[b_id].played_opponents.add(w_id)
            elif res == "1/2-1/2":
                if w_id in states:
                    states[w_id].score += 0.5
                    states[w_id].color_history.append("W")
                    if b_id is not None:
                        states[w_id].played_opponents.add(b_id)
                if b_id in states:
                    states[b_id].score += 0.5
                    states[b_id].color_history.append("B")
                    states[b_id].played_opponents.add(w_id)
            elif res == "1-0F":
                # Unplayed forfeit win: full point without playing (counts as PAB per C.04.1.c, no color)
                if w_id in states:
                    states[w_id].score += 1.0
                    states[w_id].had_pab = True
            elif res == "0-1F":
                if b_id in states:
                    states[b_id].score += 1.0
                    states[b_id].had_pab = True
            elif res == "0-0F":
                pass

        for pid, st in states.items():
            st.float_history.append(round_floats.get(pid, "-"))

    return states


def get_color_preference(state: PlayerState) -> Tuple[Optional[str], int]:
    """
    Return (preferred_color, strength) per FIDE C.04.3 Art. 1.6.
    strength: 3 = Absolute, 2 = Strong, 1 = Mild, 0 = None
    """
    hist = state.color_history
    if not hist:
        return (None, PREF_NONE)

    diff = state.color_diff
    if diff >= 2 or (len(hist) >= 2 and hist[-1] == "W" and hist[-2] == "W"):
        return ("B", PREF_ABSOLUTE)
    if diff <= -2 or (len(hist) >= 2 and hist[-1] == "B" and hist[-2] == "B"):
        return ("W", PREF_ABSOLUTE)
    if diff == 1:
        return ("B", PREF_STRONG)
    if diff == -1:
        return ("W", PREF_STRONG)

    # diff == 0 and at least 1 played game -> Mild preference for opposite of last color
    last_color = hist[-1]
    return ("B" if last_color == "W" else "W", PREF_MILD)


def is_color_compatible(p1: PlayerState, p2: PlayerState) -> bool:
    """
    FIDE C.04.3 Absolute Criterion C.3:
    A player with an Absolute preference cannot be given the opposite color.
    Therefore two players with the SAME Absolute preference cannot be paired together.
    """
    c1, s1 = get_color_preference(p1)
    c2, s2 = get_color_preference(p2)
    if s1 == PREF_ABSOLUTE and s2 == PREF_ABSOLUTE and c1 == c2:
        return False
    return True


def _compare_rank_key(st: PlayerState) -> Tuple[float, int]:
    return (-st.score, st.seed_no)


def _tiebreak_5_2_3(p1: PlayerState, p2: PlayerState, desired_color: str) -> Optional[PlayerState]:
    """
    FIDE C.04.3 Art. 5.2.3:
    Walk backwards through played color histories; at the first round (from most recent)
    where the two players had different colors, grant the desired_color to the player
    who had the OPPOSITE color in that round.
    """
    h1 = p1.color_history
    h2 = p2.color_history
    common_len = min(len(h1), len(h2))
    for offset in range(1, common_len + 1):
        c1 = h1[-offset]
        c2 = h2[-offset]
        if c1 != c2:
            # Player who had the opposite of desired_color gets desired_color
            return p1 if c1 != desired_color else p2
    return None


def allocate_colors(
    a: PlayerState,
    b: PlayerState,
    initial_color: str = "W",
) -> Tuple[PlayerState, PlayerState]:
    """
    Allocate (White, Black) for paired players a and b per FIDE C.04.3 Art. 5.2.
    """
    # Ensure p1 is higher ranked (higher score, lower seed_no)
    if _compare_rank_key(a) <= _compare_rank_key(b):
        p1, p2 = a, b
    else:
        p1, p2 = b, a

    c1, s1 = get_color_preference(p1)
    c2, s2 = get_color_preference(p2)

    # 5.2.1 Both have preferences and they are opposite -> grant both
    if c1 and c2 and c1 != c2:
        return (p1, p2) if c1 == "W" else (p2, p1)

    # One has a preference and the other has None
    if c1 and not c2:
        return (p1, p2) if c1 == "W" else (p2, p1)
    if c2 and not c1:
        return (p2, p1) if c2 == "W" else (p1, p2)

    # Both have no preference (e.g. Round 1 or zero played games)
    if not c1 and not c2:
        p1_gets_initial = (p1.seed_no % 2 == 1)
        p1_color = initial_color if p1_gets_initial else ("B" if initial_color == "W" else "W")
        return (p1, p2) if p1_color == "W" else (p2, p1)

    # Both want the SAME color (c1 == c2)
    desired = c1
    # 5.2.2 Grant the stronger preference
    if s1 > s2:
        return (p1, p2) if desired == "W" else (p2, p1)
    if s2 > s1:
        return (p2, p1) if desired == "W" else (p1, p2)

    # 5.2.3 Same strength: alternate from most recent differing round
    winner_of_color = _tiebreak_5_2_3(p1, p2, desired)
    if winner_of_color is not None:
        other = p2 if winner_of_color.id == p1.id else p1
        return (winner_of_color, other) if desired == "W" else (other, winner_of_color)

    # 5.2.4 Grant preference of the higher-ranked player (p1)
    return (p1, p2) if desired == "W" else (p2, p1)


def _pair_color_penalty(a: PlayerState, b: PlayerState, white_player: PlayerState) -> Tuple[int, int, int]:
    """
    Compute color mismatch penalty tuple for quality ranking (lower is better):
    (abs_violations, strong_mismatches, mild_mismatches)
    """
    abs_v = 0
    strong_v = 0
    mild_v = 0
    for st, assigned in ((a, "W" if white_player.id == a.id else "B"), (b, "W" if white_player.id == b.id else "B")):
        pref, strength = get_color_preference(st)
        if pref and pref != assigned:
            if strength == PREF_ABSOLUTE:
                abs_v += 1
            elif strength == PREF_STRONG:
                strong_v += 1
            elif strength == PREF_MILD:
                mild_v += 1
    return (abs_v, strong_v, mild_v)


def _can_pair_strict(a: PlayerState, b: PlayerState, allow_repeat_color: bool = False) -> bool:
    if b.id in a.played_opponents:
        return False
    if not allow_repeat_color and not is_color_compatible(a, b):
        return False
    return True


def _dutch_transposition_candidates(
    s1: List[PlayerState],
    s2: List[PlayerState],
    allow_repeat_color: bool = False,
    limit: int = 120,
) -> List[List[Tuple[PlayerState, PlayerState]]]:
    """
    Generate valid matchings of s1[0..k-1] with elements of s2 in FIDE Dutch transposition order.
    Uses recursive DFS ordering S2 candidates by original index (ascending) so the natural
    pairing s1[i] <-> s2[i] is explored first, followed by lexicographic transpositions.
    """
    k = len(s1)
    if k == 0:
        return [[]]
    if len(s2) < k:
        return []

    results: List[List[Tuple[PlayerState, PlayerState]]] = []
    used = [False] * len(s2)
    current_pairs: List[Tuple[PlayerState, PlayerState]] = []

    def dfs(idx: int) -> None:
        if len(results) >= limit:
            return
        if idx == k:
            results.append(list(current_pairs))
            return

        p1 = s1[idx]
        # Try index idx first if available, then remaining indices in ascending order
        # Wait: in standard Dutch transpositions, natural order tries i -> i first,
        # which for idx == 0 starts at 0, and if idx..k-1 matches, gives exact S1[i] vs S2[i].
        for j in range(len(s2)):
            if used[j]:
                continue
            p2 = s2[j]
            if not _can_pair_strict(p1, p2, allow_repeat_color=allow_repeat_color):
                continue
            used[j] = True
            current_pairs.append((p1, p2))
            dfs(idx + 1)
            current_pairs.pop()
            used[j] = False
            if len(results) >= limit:
                return

    dfs(0)
    return results


def _generate_s1_s2_splits(players: List[PlayerState], p: int) -> Iterable[Tuple[List[PlayerState], List[PlayerState], List[PlayerState]]]:
    """
    For a homogeneous group of n players and target p pairs (p <= n // 2):
    Yield (s1, s2, downfloaters) in FIDE Dutch exchange priority:
    1. First choose which (n - 2*p) players downfloat (lowest ranked first!).
    2. For the remaining 2*p players, first yield natural split S1 = top p, S2 = bottom p.
    3. Then yield 1-player exchanges between S1 and S2 ordered by minimal rank gap and
       lowest moved-down player (FIDE D.2).
    """
    n = len(players)
    num_floaters = n - 2 * p
    if num_floaters < 0:
        return

    # Choose downfloaters: lowest-ranked indices first (from back of list)
    if num_floaters == 0:
        floater_choices: Iterable[Tuple[int, ...]] = [()]
    else:
        # Reverse indices so lowest-ranked players are tried first as downfloaters
        rev_indices = list(range(n - 1, -1, -1))
        floater_choices = combinations(rev_indices, num_floaters)

    seen_splits: Set[Tuple[Tuple[int, ...], Tuple[int, ...]]] = set()

    for float_idx_tuple in floater_choices:
        float_set = set(float_idx_tuple)
        floaters = [players[i] for i in sorted(float_set)]
        pool = [players[i] for i in range(n) if i not in float_set]

        base_s1 = pool[:p]
        base_s2 = pool[p:]

        # 0 exchanges (natural Dutch split)
        key0 = (tuple(x.id for x in base_s1), tuple(x.id for x in base_s2))
        if key0 not in seen_splits:
            seen_splits.add(key0)
            yield (base_s1, base_s2, floaters)

        # 1-for-1 exchanges between S1 and S2 in Dutch D.2 priority:
        # Smallest difference in pairing position, moving lowest S1 down and highest S2 up
        exchanges: List[Tuple[int, int, int, int]] = []
        for i in range(p - 1, -1, -1):
            for j in range(p):
                # Rank gap proxy + prioritize moving bottom of S1 with top of S2
                exchanges.append((abs((p + j) - i), -(i), j, i * 1000 + j))
        exchanges.sort()

        for _, _, j, encoded in exchanges:
            i = encoded // 1000
            new_s1 = list(base_s1)
            new_s2 = list(base_s2)
            new_s1[i], new_s2[j] = new_s2[j], new_s1[i]
            new_s1.sort(key=_compare_rank_key)
            new_s2.sort(key=_compare_rank_key)
            key = (tuple(x.id for x in new_s1), tuple(x.id for x in new_s2))
            if key not in seen_splits:
                seen_splits.add(key)
                yield (new_s1, new_s2, floaters)


def _score_bracket_candidate(
    pairs: List[Tuple[PlayerState, PlayerState]],
    downfloaters: List[PlayerState],
    initial_color: str,
    is_last_bracket: bool,
) -> Optional[Tuple]:
    """
    Evaluate a bracket pairing candidate against FIDE Quality Criteria.
    Returns None if it violates C.2 (lowest bracket odd player already had a PAB).
    Lower tuple = better quality.
    """
    if is_last_bracket:
        if len(downfloaters) > 1:
            return None
        if len(downfloaters) == 1 and downfloaters[0].had_pab:
            return None

    abs_v = 0
    strong_v = 0
    mild_v = 0
    for a, b in pairs:
        w, _ = allocate_colors(a, b, initial_color=initial_color)
        av, sv, mv = _pair_color_penalty(a, b, w)
        abs_v += av
        strong_v += sv
        mild_v += mv

    # C.6: Minimize sum of scores of downfloaters (and prefer higher seed_no / lower-ranked floaters)
    float_score_sum = sum(f.score for f in downfloaters)
    # C.12/C.14: Avoid repeating downfloats from previous 2 rounds
    repeat_float_1 = sum(1 for f in downfloaters if f.last_float == "D")
    repeat_float_2 = sum(1 for f in downfloaters if f.prev_float == "D")
    # Prefer floating lower-ranked players (higher seed_no) -> negate seed_no sum
    float_seed_penalty = -sum(f.seed_no for f in downfloaters)

    return (
        len(downfloaters),
        abs_v,
        round(float_score_sum, 4),
        strong_v,
        mild_v,
        repeat_float_1,
        repeat_float_2,
        float_seed_penalty,
    )


def _generate_bracket_candidates(
    mdf: List[PlayerState],
    residents: List[PlayerState],
    initial_color: str,
    is_last_bracket: bool,
    allow_repeat_color: bool = False,
) -> List[Tuple[Tuple, List[Tuple[PlayerState, PlayerState]], List[PlayerState]]]:
    """
    Generate scored pairing candidates for a scorebracket consisting of incoming
    downfloaters `mdf` and `residents`, sorted from best quality to worst.
    """
    all_players = sorted(mdf + residents, key=_compare_rank_key)
    n = len(all_players)
    max_pairs = n // 2
    candidates: List[Tuple[Tuple, int, List[Tuple[PlayerState, PlayerState]], List[PlayerState]]] = []
    order_counter = 0

    if not mdf:
        # Homogeneous bracket
        for p in range(max_pairs, -1, -1):
            if is_last_bracket and (n - 2 * p) > 1:
                break
            found_for_p = False
            for s1, s2, floaters in _generate_s1_s2_splits(all_players, p):
                matchings = _dutch_transposition_candidates(
                    s1, s2, allow_repeat_color=allow_repeat_color, limit=40
                )
                for pairs in matchings:
                    q = _score_bracket_candidate(pairs, floaters, initial_color, is_last_bracket)
                    if q is None:
                        continue
                    order_counter += 1
                    candidates.append((q, order_counter, pairs, floaters))
                    found_for_p = True
                    # If ideal quality achieved (0 color issues, 0 repeat floats), keep top few and move on
                    if q[1] == 0 and q[3] == 0 and q[4] == 0 and q[5] == 0 and len(candidates) >= 8:
                        break
                if len(candidates) >= 24:
                    break
            if found_for_p and not is_last_bracket:
                # We still allow lower-p fallback in case downstream needs it, but only 1-step lower if needed
                if len(candidates) >= 16:
                    break
    else:
        # Heterogeneous bracket: first match MDF against residents, then pair remaining residents
        mdf_sorted = sorted(mdf, key=_compare_rank_key)
        res_sorted = sorted(residents, key=_compare_rank_key)
        max_mdf_pairs = min(len(mdf_sorted), len(res_sorted))

        for mdf_p in range(max_mdf_pairs, -1, -1):
            # Choose which (len(mdf) - mdf_p) MDFs float further down (lowest ranked MDFs first)
            unpaired_mdf_count = len(mdf_sorted) - mdf_p
            if is_last_bracket and (n - 2 * mdf_p) > 1 and (len(res_sorted) - mdf_p) < 2:
                pass

            mdf_subsets = list(combinations(range(len(mdf_sorted)), mdf_p))
            # Prefer pairing top-ranked MDFs first
            for mdf_idx_tuple in mdf_subsets[:12]:
                mdf_set = set(mdf_idx_tuple)
                active_mdf = [mdf_sorted[i] for i in mdf_idx_tuple]
                dropped_mdf = [mdf_sorted[i] for i in range(len(mdf_sorted)) if i not in mdf_set]

                # Match active_mdf against residents
                mdf_matchings = _dutch_transposition_candidates(
                    active_mdf, res_sorted, allow_repeat_color=allow_repeat_color, limit=25
                )
                for mdf_pairs in mdf_matchings:
                    paired_res_ids = {b.id for _, b in mdf_pairs}
                    rem_res = [r for r in res_sorted if r.id not in paired_res_ids]

                    rem_n = len(rem_res)
                    rem_max_p = rem_n // 2
                    for rp in range(rem_max_p, -1, -1):
                        if is_last_bracket and (len(dropped_mdf) + (rem_n - 2 * rp)) > 1:
                            break
                        rem_found = False
                        for s1, s2, rem_floaters in _generate_s1_s2_splits(rem_res, rp):
                            rem_matchings = _dutch_transposition_candidates(
                                s1, s2, allow_repeat_color=allow_repeat_color, limit=20
                            )
                            for rem_pairs in rem_matchings:
                                all_pairs = mdf_pairs + rem_pairs
                                all_floaters = dropped_mdf + rem_floaters
                                q = _score_bracket_candidate(
                                    all_pairs, all_floaters, initial_color, is_last_bracket
                                )
                                if q is None:
                                    continue
                                order_counter += 1
                                candidates.append((q, order_counter, all_pairs, all_floaters))
                                rem_found = True
                                if len(candidates) >= 24:
                                    break
                            if len(candidates) >= 24:
                                break
                        if rem_found and len(candidates) >= 16:
                            break
                    if len(candidates) >= 24:
                        break
                if len(candidates) >= 24:
                    break
            if candidates and len(candidates) >= 12:
                break

    # Deduplicate & sort by (quality_tuple, Dutch discovery order)
    candidates.sort(key=lambda item: (item[0], item[1]))
    seen_sigs: Set[Tuple] = set()
    unique: List[Tuple[Tuple, List[Tuple[PlayerState, PlayerState]], List[PlayerState]]] = []
    for q, _, pairs, floaters in candidates:
        sig = (
            tuple(sorted(tuple(sorted((a.id, b.id))) for a, b in pairs)),
            tuple(sorted(f.id for f in floaters)),
        )
        if sig not in seen_sigs:
            seen_sigs.add(sig)
            unique.append((q, pairs, floaters))
    return unique


def _solve_brackets(
    brackets: List[List[PlayerState]],
    initial_color: str,
    allow_repeat_color: bool = False,
) -> Optional[Tuple[List[Tuple[PlayerState, PlayerState]], Optional[PlayerState]]]:
    """
    Solve all scorebrackets top-down with backtracking across brackets.
    """
    total_brackets = len(brackets)

    def backtrack(idx: int, incoming_mdf: List[PlayerState]) -> Optional[Tuple[List[Tuple[PlayerState, PlayerState]], Optional[PlayerState]]]:
        if idx == total_brackets:
            if len(incoming_mdf) == 0:
                return ([], None)
            if len(incoming_mdf) == 1 and not incoming_mdf[0].had_pab:
                return ([], incoming_mdf[0])
            return None

        is_last = (idx == total_brackets - 1)
        residents = brackets[idx]
        candidates = _generate_bracket_candidates(
            incoming_mdf,
            residents,
            initial_color=initial_color,
            is_last_bracket=is_last,
            allow_repeat_color=allow_repeat_color,
        )

        # If this is not the last bracket and incoming+residents is non-empty,
        # try top candidates in quality order.
        for _, pairs, floaters in candidates[:12]:
            sub = backtrack(idx + 1, floaters)
            if sub is not None:
                sub_pairs, bye_player = sub
                return (pairs + sub_pairs, bye_player)

        return None

    return backtrack(0, [])


def _solve_collapsed_mrv_fallback(
    active_states: List[PlayerState],
    initial_color: str,
    max_steps: int = 8000,
) -> Optional[Tuple[List[Tuple[PlayerState, PlayerState]], Optional[PlayerState]]]:
    """
    Collapsed-bracket fallback for late rounds in small fields where greedy scorebracket
    splits hit a deadlock. Enforces C.1 (no rematches) and C.2 (no duplicate PAB) while
    minimizing score difference and color penalties via MRV backtracking.
    """
    ordered = sorted(active_states, key=_compare_rank_key)
    bye_options: List[Optional[PlayerState]]
    if len(ordered) % 2 == 1:
        bye_options = [st for st in reversed(ordered) if not st.had_pab]
        if not bye_options:
            return None
    else:
        bye_options = [None]

    for bye_player in bye_options:
        pool = [st for st in ordered if bye_player is None or st.id != bye_player.id]
        pool_ids = {st.id for st in pool}
        by_id = {st.id: st for st in pool}

        adj: Dict[int, List[PlayerState]] = {}
        for a in pool:
            cands = []
            for b in pool:
                if a.id == b.id or not _can_pair_strict(a, b, allow_repeat_color=True):
                    continue
                w, _ = allocate_colors(a, b, initial_color=initial_color)
                av, sv, mv = _pair_color_penalty(a, b, w)
                cands.append((
                    (round(abs(a.score - b.score), 4), av, sv, mv, b.seed_no),
                    b,
                ))
            cands.sort(key=lambda item: item[0])
            adj[a.id] = [b for _, b in cands]

        steps = 0

        def dfs(remaining: Set[int], acc: List[Tuple[PlayerState, PlayerState]]) -> Optional[List[Tuple[PlayerState, PlayerState]]]:
            nonlocal steps
            if not remaining:
                return acc
            steps += 1
            if steps > max_steps:
                return None

            # Pick the most constrained player (MRV) first; tiebreak by higher score / lower seed
            chosen_id = None
            chosen_opts: List[PlayerState] = []
            best_key = None
            for pid in remaining:
                opts = [b for b in adj[pid] if b.id in remaining]
                if not opts:
                    return None
                st = by_id[pid]
                key = (len(opts), -st.score, st.seed_no)
                if best_key is None or key < best_key:
                    best_key = key
                    chosen_id = pid
                    chosen_opts = opts

            assert chosen_id is not None
            p = by_id[chosen_id]
            next_base = remaining - {chosen_id}
            for opp in chosen_opts:
                res = dfs(next_base - {opp.id}, acc + [(p, opp)])
                if res is not None:
                    return res
            return None

        matched = dfs(pool_ids, [])
        if matched is not None:
            return (matched, bye_player)

    return None


def generate_fide_pairings(
    players: Sequence[PlayerRecord],
    historical_pairings: Sequence[dict],
    round_number: int,
    initial_color: str = "W",
    requested_half_byes: Optional[Set[int]] = None,
    requested_zero_byes: Optional[Set[int]] = None,
) -> List[PlannedBoard]:
    """
    Generate pairings for `round_number` using the Official FIDE Dutch System.

    Returns an ordered list of PlannedBoard objects.
    """
    half_byes = requested_half_byes or set()
    zero_byes = requested_zero_byes or set()

    states = compute_player_states(players, historical_pairings)
    active_states = [
        st for st in states.values()
        if st.player.is_active and st.id not in half_byes and st.id not in zero_byes
    ]
    active_states.sort(key=_compare_rank_key)

    if len(active_states) == 0 and not half_byes and not zero_byes:
        raise PairingError("No active players available to pair.")

    # Group into scorebrackets descending
    brackets_map: Dict[float, List[PlayerState]] = {}
    for st in active_states:
        brackets_map.setdefault(round(st.score, 2), []).append(st)

    brackets = [brackets_map[sc] for sc in sorted(brackets_map.keys(), reverse=True)]

    solution: Optional[Tuple[List[Tuple[PlayerState, PlayerState]], Optional[PlayerState]]] = None
    if brackets:
        # Pass 1: Strict FIDE C.1, C.2, C.3
        solution = _solve_brackets(brackets, initial_color=initial_color, allow_repeat_color=False)
        # Pass 2: If strict C.3 makes a pairing mathematically impossible (e.g. small pool late rounds),
        # relax C.3 while still strictly preserving C.1 (no rematches) and C.2 (no duplicate PAB).
        if solution is None:
            solution = _solve_brackets(brackets, initial_color=initial_color, allow_repeat_color=True)
        # Pass 3: If strict bracket splits deadlocked in very late rounds (e.g. 10 rounds in a 20-player pool),
        # collapse scorebrackets using MRV matching while strictly preserving C.1 (no rematches) and C.2 (no duplicate PAB).
        if solution is None:
            solution = _solve_collapsed_mrv_fallback(active_states, initial_color=initial_color)
        if solution is None:
            raise PairingError(
                "Could not find a valid FIDE pairing without rematches or duplicate byes. "
                "Consider reducing total rounds for this player count."
            )
    else:
        solution = ([], None)

    raw_pairs, pab_player = solution

    # Allocate colors and sort boards per FIDE board ordering:
    # 1. Higher score of pair (desc)
    # 2. Sum of scores of pair (desc)
    # 3. Higher-ranked player's seed_no (asc)
    colored_boards: List[Tuple[Tuple[float, float, int], PlayerState, PlayerState]] = []
    for a, b in raw_pairs:
        white_st, black_st = allocate_colors(a, b, initial_color=initial_color)
        max_sc = max(white_st.score, black_st.score)
        sum_sc = white_st.score + black_st.score
        min_seed = min(white_st.seed_no, black_st.seed_no)
        colored_boards.append(((-max_sc, -sum_sc, min_seed), white_st, black_st))

    colored_boards.sort(key=lambda item: item[0])

    planned: List[PlannedBoard] = []
    for idx, (_, w_st, b_st) in enumerate(colored_boards, start=1):
        planned.append(
            PlannedBoard(
                board_number=idx,
                white_player_id=w_st.id,
                black_player_id=b_st.id,
                result="*",
                is_bye=False,
            )
        )

    next_board = len(planned) + 1
    if pab_player is not None:
        planned.append(
            PlannedBoard(
                board_number=next_board,
                white_player_id=pab_player.id,
                black_player_id=None,
                result="BYE",
                is_bye=True,
            )
        )
        next_board += 1

    # Add requested half-point / zero-point byes at bottom
    for pid in sorted(half_byes):
        if pid in states and states[pid].player.is_active:
            planned.append(
                PlannedBoard(
                    board_number=next_board,
                    white_player_id=pid,
                    black_player_id=None,
                    result="HALF_BYE",
                    is_bye=True,
                )
            )
            next_board += 1

    for pid in sorted(zero_byes):
        if pid in states and states[pid].player.is_active:
            planned.append(
                PlannedBoard(
                    board_number=next_board,
                    white_player_id=pid,
                    black_player_id=None,
                    result="ZERO_BYE",
                    is_bye=True,
                )
            )
            next_board += 1

    return planned


def compute_standings(
    players: Sequence[PlayerRecord],
    all_pairings: Sequence[dict],
) -> List[dict]:
    """
    Compute official FIDE standings and tiebreaks:
    1. Points (descending)
    2. Buchholz Cut 1 (BH-C1, sum of opponents' scores minus lowest opponent score)
    3. Buchholz (BH, sum of all opponents' scores; unplayed rounds use player's own score per FIDE C.07 virtual opponent)
    4. Sonneborn-Berger (SB)
    5. Number of Wins (WIN)
    6. Wins with Black (WB)
    7. Start Rank / Seed No (ascending)
    """
    states = compute_player_states(players, all_pairings)
    player_ids = {p.id for p in players}

    # Build per-player match history for tiebreak calculation
    # Entries: (opponent_id or None if unplayed, points_scored_by_player, played_bool, color)
    match_records: Dict[int, List[Tuple[Optional[int], float, bool, Optional[str]]]] = {
        pid: [] for pid in player_ids
    }
    wins_count: Dict[int, int] = {pid: 0 for pid in player_ids}
    black_wins_count: Dict[int, int] = {pid: 0 for pid in player_ids}

    for row in all_pairings:
        w_id = row["white_player_id"]
        b_id = row.get("black_player_id")
        res = (row.get("result") or "*").strip()
        is_bye = bool(row.get("is_bye")) or b_id is None

        if res == "*":
            continue

        if is_bye:
            if w_id in match_records:
                pts = 1.0 if res == "BYE" else (0.5 if res == "HALF_BYE" else 0.0)
                match_records[w_id].append((None, pts, False, None))
            continue

        if res == "1-0":
            if w_id in match_records:
                match_records[w_id].append((b_id, 1.0, True, "W"))
                wins_count[w_id] += 1
            if b_id in match_records:
                match_records[b_id].append((w_id, 0.0, True, "B"))
        elif res == "0-1":
            if w_id in match_records:
                match_records[w_id].append((b_id, 0.0, True, "W"))
            if b_id in match_records:
                match_records[b_id].append((w_id, 1.0, True, "B"))
                wins_count[b_id] += 1
                black_wins_count[b_id] += 1
        elif res == "1/2-1/2":
            if w_id in match_records:
                match_records[w_id].append((b_id, 0.5, True, "W"))
            if b_id in match_records:
                match_records[b_id].append((w_id, 0.5, True, "B"))
        elif res == "1-0F":
            if w_id in match_records:
                match_records[w_id].append((None, 1.0, False, None))
            if b_id in match_records:
                match_records[b_id].append((None, 0.0, False, None))
        elif res == "0-1F":
            if w_id in match_records:
                match_records[w_id].append((None, 0.0, False, None))
            if b_id in match_records:
                match_records[b_id].append((None, 1.0, False, None))
        elif res == "0-0F":
            if w_id in match_records:
                match_records[w_id].append((None, 0.0, False, None))
            if b_id in match_records:
                match_records[b_id].append((None, 0.0, False, None))

    standings_rows: List[dict] = []
    for p in players:
        pid = p.id
        st = states[pid]
        opp_scores: List[float] = []
        sb = 0.0
        for opp_id, pts_scored, played, _ in match_records[pid]:
            if played and opp_id is not None and opp_id in states:
                opp_score = states[opp_id].score
                opp_scores.append(opp_score)
                sb += pts_scored * opp_score
            else:
                # FIDE C.07 virtual opponent for unplayed rounds contributes own score for Buchholz
                opp_scores.append(st.score)

        bh = sum(opp_scores)
        bh_cut1 = (bh - min(opp_scores)) if len(opp_scores) > 1 else bh
        played_games = sum(1 for _, _, played, _ in match_records[pid] if played)

        standings_rows.append(
            {
                "player_id": pid,
                "seed_no": p.seed_no,
                "name": p.name,
                "roll_no": p.roll_no,
                "chess_username": p.chess_username,
                "rating": p.rating,
                "title": p.title,
                "is_active": p.is_active,
                "points": round(st.score, 2),
                "bh_cut1": round(bh_cut1, 2),
                "bh": round(bh, 2),
                "sb": round(sb, 2),
                "wins": wins_count[pid],
                "black_wins": black_wins_count[pid],
                "games_played": played_games,
            }
        )

    standings_rows.sort(
        key=lambda row: (
            -row["points"],
            -row["bh_cut1"],
            -row["bh"],
            -row["sb"],
            -row["wins"],
            -row["black_wins"],
            row["seed_no"],
        )
    )

    for rank_idx, row in enumerate(standings_rows, start=1):
        row["rank"] = rank_idx

    return standings_rows
