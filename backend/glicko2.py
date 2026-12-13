"""
Official Glicko-2 Rating Engine for IIT Kanpur Chess Club Tournaments.

Implements Mark Glickman's Glicko-2 specification with:
- Base rating = 1000.0 (provisional '?' shown when RD > 110.0)
- Initial RD = 350.0, Minimum RD = 30.0
- Initial volatility (sigma) = 0.06, system constant tau = 0.5
- NO inactivity RD inflation: players who do not play in a tournament keep their
  existing (rating, rd, volatility) completely unchanged.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

GLICKO2_SCALE = 173.7178
BASE_RATING = 1000.0
DEFAULT_RATING = 1000.0
DEFAULT_RD = 350.0
MIN_RD = 30.0
PROVISIONAL_RD_THRESHOLD = 110.0
DEFAULT_VOLATILITY = 0.06
TAU = 0.5
CONVERGENCE_TOLERANCE = 1e-6
MIN_RATING = 100.0


@dataclass(frozen=True)
class GlickoPlayer:
    player_id: int
    rating: float = DEFAULT_RATING
    rd: float = DEFAULT_RD
    volatility: float = DEFAULT_VOLATILITY


@dataclass(frozen=True)
class GlickoMatch:
    opponent_rating: float
    opponent_rd: float
    score: float  # 1.0 = win, 0.5 = draw, 0.0 = loss


@dataclass(frozen=True)
class GlickoUpdateResult:
    player_id: int
    rating_before: float
    rd_before: float
    rating_after: float
    rd_after: float
    volatility_after: float
    games_played: int
    score: float


def format_iitk_rating(rating: float, rd: float) -> str:
    rounded = int(round(rating))
    return f"{rounded}?" if rd > PROVISIONAL_RD_THRESHOLD else str(rounded)


def _to_mu(rating: float) -> float:
    return (rating - BASE_RATING) / GLICKO2_SCALE


def _to_phi(rd: float) -> float:
    return rd / GLICKO2_SCALE


def _from_mu(mu: float) -> float:
    return BASE_RATING + GLICKO2_SCALE * mu


def _from_phi(phi: float) -> float:
    return GLICKO2_SCALE * phi


def _g(phi: float) -> float:
    return 1.0 / math.sqrt(1.0 + (3.0 * phi * phi) / (math.pi * math.pi))


def _E(mu: float, mu_j: float, phi_j: float) -> float:
    return 1.0 / (1.0 + math.exp(-_g(phi_j) * (mu - mu_j)))


def update_player_glicko2(
    player: GlickoPlayer,
    matches: Sequence[GlickoMatch],
    tau: float = TAU,
) -> GlickoUpdateResult:
    """
    Update a single player's Glicko-2 rating after a rating period (tournament).
    If `matches` is empty, rating, RD, and volatility remain unchanged (no inactivity RD decay).
    """
    if not matches:
        return GlickoUpdateResult(
            player_id=player.player_id,
            rating_before=player.rating,
            rd_before=player.rd,
            rating_after=player.rating,
            rd_after=player.rd,
            volatility_after=player.volatility,
            games_played=0,
            score=0.0,
        )

    mu = _to_mu(player.rating)
    phi = _to_phi(player.rd)
    sigma = player.volatility

    # Steps 3 & 4: Compute estimated variance (v) and estimated improvement (delta)
    v_inv = 0.0
    delta_sum = 0.0
    total_score = 0.0

    for m in matches:
        mu_j = _to_mu(m.opponent_rating)
        phi_j = _to_phi(m.opponent_rd)
        g_j = _g(phi_j)
        e_j = _E(mu, mu_j, phi_j)

        v_inv += (g_j * g_j) * e_j * (1.0 - e_j)
        delta_sum += g_j * (m.score - e_j)
        total_score += m.score

    v = 1.0 / v_inv
    delta = v * delta_sum

    # Step 5: Determine new volatility sigma' via Illinois root-finding algorithm
    a = math.log(sigma * sigma)
    delta_sq = delta * delta
    phi_sq = phi * phi

    def f(x: float) -> float:
        exp_x = math.exp(x)
        denom = phi_sq + v + exp_x
        term1 = (exp_x * (delta_sq - phi_sq - v - exp_x)) / (2.0 * denom * denom)
        term2 = (x - a) / (tau * tau)
        return term1 - term2

    A = a
    if delta_sq > phi_sq + v:
        B = math.log(delta_sq - phi_sq - v)
    else:
        k = 1
        while f(a - k * tau) < 0:
            k += 1
        B = a - k * tau

    fA = f(A)
    fB = f(B)

    while abs(B - A) > CONVERGENCE_TOLERANCE:
        C = A + ((A - B) * fA) / (fB - fA)
        fC = f(C)
        if fC * fB <= 0:
            A = B
            fA = fB
        else:
            fA = fA / 2.0
        B = C
        fB = fC

    sigma_prime = math.exp(A / 2.0)

    # Step 6: Update rating deviation to pre-rating period value phi*
    phi_star = math.sqrt(phi_sq + sigma_prime * sigma_prime)

    # Step 7: Update rating and RD
    phi_prime = 1.0 / math.sqrt((1.0 / (phi_star * phi_star)) + (1.0 / v))
    mu_prime = mu + (phi_prime * phi_prime) * delta_sum

    # Step 8: Convert back to IITK rating scale
    new_rating = max(MIN_RATING, round(_from_mu(mu_prime), 2))
    new_rd = max(MIN_RD, min(DEFAULT_RD, round(_from_phi(phi_prime), 2)))

    return GlickoUpdateResult(
        player_id=player.player_id,
        rating_before=round(player.rating, 2),
        rd_before=round(player.rd, 2),
        rating_after=new_rating,
        rd_after=new_rd,
        volatility_after=round(sigma_prime, 6),
        games_played=len(matches),
        score=round(total_score, 2),
    )


def rate_tournament_glicko2(
    players_by_id: Dict[int, GlickoPlayer],
    played_games: Iterable[Tuple[int, int, str]],
) -> Dict[int, GlickoUpdateResult]:
    """
    Compute simultaneous Glicko-2 rating updates for all participants of a tournament.

    `played_games` is an iterable of (white_id, black_id, result) where result is
    '1-0', '0-1', or '1/2-1/2'. Non-played results (forfeits, byes) are ignored.
    All updates use pre-tournament ratings & RDs so round order does not bias results.
    """
    matches_by_player: Dict[int, List[GlickoMatch]] = {pid: [] for pid in players_by_id}

    for white_id, black_id, result in played_games:
        if result not in ("1-0", "0-1", "1/2-1/2"):
            continue
        if white_id not in players_by_id or black_id not in players_by_id:
            continue

        w_player = players_by_id[white_id]
        b_player = players_by_id[black_id]

        if result == "1-0":
            w_score, b_score = 1.0, 0.0
        elif result == "0-1":
            w_score, b_score = 0.0, 1.0
        else:
            w_score, b_score = 0.5, 0.5

        matches_by_player[white_id].append(
            GlickoMatch(opponent_rating=b_player.rating, opponent_rd=b_player.rd, score=w_score)
        )
        matches_by_player[black_id].append(
            GlickoMatch(opponent_rating=w_player.rating, opponent_rd=w_player.rd, score=b_score)
        )

    results: Dict[int, GlickoUpdateResult] = {}
    for pid, player in players_by_id.items():
        if matches_by_player[pid]:
            results[pid] = update_player_glicko2(player, matches_by_player[pid])

    return results
