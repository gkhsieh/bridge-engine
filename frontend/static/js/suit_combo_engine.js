// Suit-combination solving engine -- adapted from Free Finesse
// (https://github.com/elkhrt/free-finesse, suit-combos/main.js), BSD
// 2-Clause licensed:
//
//   Copyright 2010 Edward Lockhart
//
//   Redistribution and use in source and binary forms, with or without
//   modification, are permitted provided that the following conditions are
//   met:
//   1. Redistributions of source code must retain the above copyright
//      notice, this list of conditions and the following disclaimer.
//   2. Redistributions in binary form must reproduce the above copyright
//      notice, this list of conditions and the following disclaimer in the
//      documentation and/or other materials provided with the distribution.
//   THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS
//   IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED
//   TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A
//   PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
//   HOLDER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
//   SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED
//   TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR
//   PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF
//   LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING
//   NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
//   SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
//
// Kept as close to the original as possible (verified directly against
// known suit combinations -- AKQ opposite xxx gives exactly 3 tricks 100%
// of the time; AQT9 opposite xxx, the classic double finesse, gives a
// sensible Pareto frontier of lines; AKJT opposite xxxx missing the queen
// gives two lines trading expected value for make-4 odds -- all match
// real bridge theory). Functional changes, both purely in LineTree (which
// only reconstructs an already-confirmed-feasible line for narration --
// LineChecker/LineSolver, which actually decide feasibility and search
// for lines, are untouched): check_p1 now also records WHICH hand
// (0=North, 1=South) leads each line's first card, since the original
// only tracked the card's rank; and check_p1 through check_p4 return a
// self-describing node (`{type:"lead"|"response", ...}` or null) instead
// of a bare array, so a caller can walk the WHOLE tree trick by trick
// instead of just trick 1's immediate response (see line_narratives and
// suit_combo_tab.js's scSummarizeTrick). Also added: a time budget on
// LineSolver (see its own comment) so a combination whose search space
// blows up combinatorially aborts with partial results instead of
// hanging; a new SplitSolver class (see its own comment) that speeds up
// expand_single_combination_lines; and a final narrowing step in
// LineSolver.solve() that keeps only the best line for each of a small,
// fixed set of goals (mirroring real SuitPlay's own results table)
// instead of showing the full Pareto frontier. Dropped entirely: the
// original's own DOM-rendering code (AnalysisResult.make_row) and its
// single-page app state/URL/init wiring (state, do_analysis, display,
// analyze, refilter, init) -- this app builds its own UI around the
// engine classes/functions below instead (see suit_combo_tab.js).

function cards_from_string(str) {
  if (str == "none" || !str) return new Set();
  return new Set(Array.from(str.toUpperCase()).map((ch) => "23456789TJQKA".indexOf(ch)));
}

function cards_to_string(cards) {
  if (!cards.length) return "";
  return [...cards].sort((x, y) => y - x).map((c) => "23456789TJQKA"[c]).join("");
}

// Same as cards_to_string, but ranks 9-and-below display as "x" (matching
// real SuitPlay's own "every possible split" table, e.g. "KQxxxx") --
// purely a readability simplification for a table whose ROWS are already
// collapsed by DD-equivalence groups (see `groups`' own comment); it does
// not change which splits exist or how many, only how a rank prints.
function cards_to_display_string(cards) {
  if (!cards.length) return "";
  const RANKS = "23456789TJQKA";
  return [...cards]
    .sort((x, y) => y - x)
    .map((c) => (c <= 7 ? "x" : RANKS[c]))
    .join("");
}

function nCr(n, r) {
  let rv = 1;
  for (let i = 0; i < r; i++) rv = (rv * (n - i)) / (i + 1);
  return rv;
}

function sum(arr) {
  return arr.reduce((a, b) => a + b, 0);
}

function canonical_splits(groups) {
  function* partial(i, count, e, w) {
    if (i == groups.length) {
      yield [e, w, count];
    } else {
      for (let j = 0; j <= groups[i]; j++) {
        yield* partial(i + 1, count * nCr(groups[i], j), e.concat([j]), w.concat([groups[i] - j]));
      }
    }
  }
  return Array.from(partial(0, 1, [], [])).sort((a, b) => sum(b[0]) - sum(a[0]));
}

// Groups the 13 ranks into runs owned by the same seat (0=North, 1=South,
// 2=outstanding) -- e.g. holding North=AQT9/South=432 against outstanding
// KJ8765, the outstanding cards collapse into runs {KJ} and {8765} (J and
// 8 aren't adjacent -- T9 sits between them, held by North), same
// DD-equivalence idea already used elsewhere in this app (opening_lead
// .py's _equivalence_groups): touching cards with the same owner and
// nothing else between them are interchangeable for solving purposes,
// which keeps the search space small regardless of how long a suit is.
function groups(N, S) {
  const groups = [];
  for (let i = 0; i < 13; ++i) {
    const owner = N.has(i) ? 0 : S.has(i) ? 1 : 2;
    if (i == 0 || groups[groups.length - 1][owner] == 0) groups.push([0, 0, 0]);
    groups[groups.length - 1][owner]++;
  }
  return groups;
}

// Standard vacant-space suit-split probability: of the C(26,13) ways to
// deal the 26 cards NOT held by North/South into two 13-card E/W hands,
// how many put exactly this many outstanding cards in each.
function split_prob(ewc) {
  const e = ewc[0].reduce((a, b) => a + b, 0);
  const w = ewc[1].reduce((a, b) => a + b, 0);
  const c = ewc[2];
  return (c * nCr(26 - e - w, 13 - e)) / 10400600;
}

class SuitCombination {
  constructor(N, S) {
    this.groups = groups(N, S);
    this.splits = canonical_splits(this.groups.map((g) => g[2]));
    this.prob = this.splits.map(split_prob);
  }

  group_to_card(group) {
    let c = 0;
    for (let g = 0; g < group; ++g) c += this.groups[g][0] + this.groups[g][1] + this.groups[g][2];
    return "23456789TJQKA"[c];
  }

  group_to_cards(group) {
    let c = 0;
    for (let g = 0; g < group; ++g) c += this.groups[g][0] + this.groups[g][1] + this.groups[g][2];
    return "23456789TJQKA".slice(c, c + this.groups[group][2]);
  }

  split_to_cards(split) {
    const e = [];
    const w = [];
    let c = 0;
    for (let g = 0; g < this.groups.length; ++g) {
      for (let i = 0; i < split[0][g]; ++i) e.push(c++);
      for (let i = 0; i < split[1][g]; ++i) w.push(c++);
      c += this.groups[g][0] + this.groups[g][1];
    }
    return [e, w];
  }

  split_to_string(split) {
    const cards = this.split_to_cards(split);
    return cards_to_string(cards[1]) + " - " + cards_to_string(cards[0]);
  }

  // Same as split_to_string, but see cards_to_display_string's own
  // comment -- used by the "every possible split" table specifically.
  split_to_display_string(split) {
    const cards = this.split_to_cards(split);
    return cards_to_display_string(cards[1]) + " - " + cards_to_display_string(cards[0]);
  }
}

// Answers "is it feasible for a single strategy to guarantee at least
// trick_targets[i] tricks against split i, simultaneously for every split
// with a nonzero target" -- a minimax search over declarer's plays (p1,
// p3: chooses freely) and the defense's plays (p2, p4: must work against
// every still-live target layout, i.e. the defense gets to choose
// differently in worlds the defense's own cards actually distinguish).
// Used by LineSolver to discover which trick-count vectors are actually
// achievable by ONE line, not just achievable split-by-split in isolation
// (which would silently assume declarer gets to see the split in advance).
class LineChecker {
  constructor(suit_combination) {
    this.num_groups = suit_combination.groups.length;
    this.dealt_ns = [suit_combination.groups.map((g) => g[0]), suit_combination.groups.map((g) => g[1])];
    this.dealt_ew = suit_combination.splits.map((tc) => [tc[0], tc[1]]);
    this.tricks_total = Math.max(sum(this.dealt_ns[0]), sum(this.dealt_ns[1]));
  }

  check_p1(targets_in, turn) {
    const targets = targets_in.filter(
      (lt) => lt[1] > 0 && Math.max(sum(lt[0][0]), sum(lt[0][1])) + lt[1] > this.tricks_total
    );
    if (!targets.length) return true;
    if (targets.some((lt) => lt[1] + Math.floor(turn / 4) > this.tricks_total)) return false;
    for (let play = 0; play < this.num_groups; ++play) {
      for (let player = 0; player < 2; ++player) {
        if (this.played_ns[player][play] < this.dealt_ns[player][play]) {
          this.plays[turn] = play;
          this.played_ns[player][play]++;
          const counter = this.check_p2(targets, turn + 1, player);
          this.played_ns[player][play]--;
          if (!counter) return true;
        }
      }
    }
    return false;
  }

  check_p2(targets_in, turn, player) {
    for (let play = 0; play < this.num_groups; ++play) {
      const remaining_layouts = targets_in.filter((lt) => lt[0][player][play] > this.played_ew[player][play]);
      if (remaining_layouts.length) {
        this.plays[turn] = play;
        this.played_ew[player][play]++;
        const counter = this.check_p3(remaining_layouts, turn + 1, 1 - player);
        this.played_ew[player][play]--;
        if (!counter) return true;
      }
    }
    const void_layouts = targets_in.filter((lt) => sum(lt[0][player]) <= Math.floor(turn / 4));
    if (void_layouts.length) {
      this.plays[turn] = -1;
      return !this.check_p3(void_layouts, turn + 1, 1 - player);
    }
    return false;
  }

  check_p3(targets, turn, player) {
    if (this.is_void_NS(player)) {
      this.plays[turn] = -1;
      return !this.check_p4(targets, turn + 1, player);
    }
    for (let play = 0; play < this.num_groups; ++play) {
      if (this.played_ns[player][play] < this.dealt_ns[player][play]) {
        this.plays[turn] = play;
        this.played_ns[player][play]++;
        const counter = this.check_p4(targets, turn + 1, player);
        this.played_ns[player][play]--;
        if (!counter) return true;
      }
    }
    return false;
  }

  check_p4(targets_in, turn, player) {
    for (let play = 0; play < this.num_groups; ++play) {
      const remaining_layouts = targets_in.filter((lt) => lt[0][player][play] > this.played_ew[player][play]);
      if (remaining_layouts.length) {
        this.plays[turn] = play;
        this.played_ew[player][play]++;
        const counter = this.check_p5(remaining_layouts, turn + 1);
        this.played_ew[player][play]--;
        if (!counter) return true;
      }
    }
    const void_layouts = targets_in.filter((lt) => sum(lt[0][player]) <= Math.floor(turn / 4));
    if (void_layouts.length) {
      this.plays[turn] = -1;
      return !this.check_p5(void_layouts, turn + 1);
    }
    return false;
  }

  is_void_NS(player) {
    for (let play = 0; play < this.num_groups; ++play) {
      if (this.played_ns[player][play] < this.dealt_ns[player][play]) return false;
    }
    return true;
  }

  check_p5(layouts, turn) {
    const i = turn - 4;
    const is_ns_trick =
      (this.plays[i + 0] > this.plays[i + 1] && this.plays[i + 0] > this.plays[i + 3]) ||
      (this.plays[i + 2] > this.plays[i + 1] && this.plays[i + 2] > this.plays[i + 3]);
    const next_layouts = layouts.map((lt) => [lt[0], lt[1] - is_ns_trick]);
    return this.check_p1(next_layouts, turn);
  }

  feasible(trick_targets) {
    this.played_ns = [new Array(this.num_groups).fill(0), new Array(this.num_groups).fill(0)];
    this.played_ew = [new Array(this.num_groups).fill(0), new Array(this.num_groups).fill(0)];
    this.plays = new Array(4 * this.tricks_total).fill(-1);
    const layout_targets = [];
    for (let i = 0; i < this.dealt_ew.length; ++i) {
      if (trick_targets[i]) layout_targets.push([this.dealt_ew[i], trick_targets[i]]);
    }
    return this.check_p1(layout_targets, 0);
  }
}

// Same recursive structure as LineChecker, but builds and returns the
// actual game tree for an already-confirmed-feasible line, instead of
// just a yes/no -- used afterward to describe the whole line, trick by
// trick (see line_narratives). Only ever called on trick_targets
// LineChecker has already confirmed feasible, so a bare feasibility
// re-check isn't needed here.
class LineTree {
  constructor(suit_combination) {
    this.num_groups = suit_combination.groups.length;
    this.dealt_ns = [suit_combination.groups.map((g) => g[0]), suit_combination.groups.map((g) => g[1])];
    this.dealt_ew = suit_combination.splits.map((tc) => [tc[0], tc[1]]);
    this.tricks_total = Math.max(sum(this.dealt_ns[0]), sum(this.dealt_ns[1]));
  }

  // Every node below is one of: a "lead" node `{type:"lead", player, group,
  // next}` (one hand's own choice -- from check_p1 or, when the other hand
  // isn't void yet, check_p3), a "response" node `{type:"response",
  // branches}` (the defense's genuine choice -- from check_p2 or check_p4,
  // or from check_p3 when it defers straight to check_p4 because that hand
  // is void), or `null` (no more relevant tricks -- the rest play out
  // automatically). This is presentation-only bookkeeping layered onto the
  // original Free Finesse recursion: the feasibility conditions themselves
  // (targets filtering, is_void_NS, etc.) are untouched, so which line gets
  // walked can't change, only how its shape is reported. See
  // line_narratives, which walks the whole tree instead of just trick 1.
  check_p1(targets_in, turn) {
    const targets = targets_in.filter(
      (lt) => lt[1] > 0 && Math.max(sum(lt[0][0]), sum(lt[0][1])) + lt[1] > this.tricks_total
    );
    if (!targets.length) return null;
    if (targets.some((lt) => lt[1] + Math.floor(turn / 4) > this.tricks_total)) return false;
    for (let play = this.num_groups - 1; play >= 0; --play) {
      for (let player = 0; player < 2; ++player) {
        if (this.played_ns[player][play] < this.dealt_ns[player][play]) {
          this.plays[turn] = play;
          this.played_ns[player][play]++;
          const next = this.check_p2(targets, turn + 1, player);
          this.played_ns[player][play]--;
          // `player` (which hand -- 0=North, 1=South -- leads this card)
          // is threaded through here even though the original Free
          // Finesse code didn't keep it, since a recommendation needs to
          // say which hand to play from, not just which rank.
          if (next !== false) return { type: "lead", player, group: play, next };
        }
      }
    }
    return false;
  }

  check_p2(targets_in, turn, player) {
    const branches = [];
    for (let play = 0; play < this.num_groups; ++play) {
      const remaining_layouts = targets_in.filter((lt) => lt[0][player][play] > this.played_ew[player][play]);
      if (remaining_layouts.length) {
        this.plays[turn] = play;
        this.played_ew[player][play]++;
        const next = this.check_p3(remaining_layouts, turn + 1, 1 - player);
        this.played_ew[player][play]--;
        if (next === false) return false;
        branches.push({ void: false, group: play, next });
      }
    }
    const void_layouts = targets_in.filter((lt) => sum(lt[0][player]) <= Math.floor(turn / 4));
    if (void_layouts.length) {
      this.plays[turn] = -1;
      const next = this.check_p3(void_layouts, turn + 1, 1 - player);
      if (next === false) return false;
      branches.push({ void: true, next });
    }
    return { type: "response", branches };
  }

  check_p3(targets_in, turn, player) {
    if (this.is_void_NS(player)) {
      this.plays[turn] = -1;
      return this.check_p4(targets_in, turn + 1, player);
    }
    for (let play = 0; play < this.num_groups; ++play) {
      if (this.played_ns[player][play] < this.dealt_ns[player][play]) {
        this.plays[turn] = play;
        this.played_ns[player][play]++;
        const next = this.check_p4(targets_in, turn + 1, player);
        this.played_ns[player][play]--;
        if (next !== false) return { type: "lead", player, group: play, next };
      }
    }
    return false;
  }

  check_p4(targets_in, turn, player) {
    const branches = [];
    for (let play = 0; play < this.num_groups; ++play) {
      const remaining_layouts = targets_in.filter((lt) => lt[0][player][play] > this.played_ew[player][play]);
      if (remaining_layouts.length) {
        this.plays[turn] = play;
        this.played_ew[player][play]++;
        const next = this.check_p5(remaining_layouts, turn + 1);
        this.played_ew[player][play]--;
        if (next === false) return false;
        branches.push({ void: false, group: play, next });
      }
    }
    const void_layouts = targets_in.filter((lt) => sum(lt[0][player]) <= Math.floor(turn / 4));
    if (void_layouts.length) {
      this.plays[turn] = -1;
      const next = this.check_p5(void_layouts, turn + 1);
      if (next === false) return false;
      branches.push({ void: true, next });
    }
    return { type: "response", branches };
  }

  is_void_NS(player) {
    for (let play = 0; play < this.num_groups; ++play) {
      if (this.played_ns[player][play] < this.dealt_ns[player][play]) return false;
    }
    return true;
  }

  check_p5(layouts, turn) {
    const i = turn - 4;
    const is_ns_trick =
      (this.plays[i + 0] > this.plays[i + 1] && this.plays[i + 0] > this.plays[i + 3]) ||
      (this.plays[i + 2] > this.plays[i + 1] && this.plays[i + 2] > this.plays[i + 3]);
    const next_layouts = layouts.map((lt) => [lt[0], lt[1] - is_ns_trick]);
    return this.check_p1(next_layouts, turn);
  }

  tree_for_line(trick_targets) {
    this.played_ns = [new Array(this.num_groups).fill(0), new Array(this.num_groups).fill(0)];
    this.played_ew = [new Array(this.num_groups).fill(0), new Array(this.num_groups).fill(0)];
    this.plays = new Array(4 * this.tricks_total).fill(-1);
    const layout_targets = [];
    for (let i = 0; i < this.dealt_ew.length; ++i) {
      if (trick_targets[i]) layout_targets.push([this.dealt_ew[i], trick_targets[i]]);
    }
    return this.check_p1(layout_targets, 0);
  }
}

// Solves ONE fully-known split -- a plain double-dummy minimax, no hidden
// information at all (this is why real SuitPlay-style tools are fast:
// solving one known layout is trivial; LineChecker's own harder job is
// tracking many layouts AT ONCE, since declarer doesn't get to see the
// split in advance). Used by LineSolver.expand_single_combination_lines to
// find each split's own independent best trick count directly instead of
// via repeated LineChecker.feasible() calls (mathematically the same
// result -- feasible() with only ONE split's target nonzero reduces to
// exactly this single-layout problem -- just far fewer, far cheaper calls
// to get there). Not used to build multi-split lines directly: a tree
// optimized for one split alone doesn't account for what other splits
// need, which is exactly the job LineChecker/LineSeeder already do -- see
// IDEAS.md for the fuller story of why replacing them with a per-split
// decomposition (attempted, then reverted) missed well-known lines like
// KQT opposite xxx's textbook 54.84% safety play.
class SplitSolver {
  constructor(numGroups, dealtNs, ew, tricksTotal) {
    this.num_groups = numGroups;
    this.dealt_ns = dealtNs;
    this.ew = ew;
    this.tricks_total = tricksTotal;
  }

  solve() {
    this.played_ns = [new Array(this.num_groups).fill(0), new Array(this.num_groups).fill(0)];
    this.played_ew = [new Array(this.num_groups).fill(0), new Array(this.num_groups).fill(0)];
    return this.p1(0);
  }

  is_void_ns(player) {
    for (let g = 0; g < this.num_groups; ++g) {
      if (this.played_ns[player][g] < this.dealt_ns[player][g]) return false;
    }
    return true;
  }

  p1(turn) {
    if (turn >= 4 * this.tricks_total) return 0;
    let best = 0;
    let any = false;
    for (let play = 0; play < this.num_groups; ++play) {
      for (let player = 0; player < 2; ++player) {
        if (this.played_ns[player][play] < this.dealt_ns[player][play]) {
          this.played_ns[player][play]++;
          const tricks = this.p2(turn + 1, player, [play]);
          this.played_ns[player][play]--;
          if (!any || tricks > best) {
            best = tricks;
            any = true;
          }
        }
      }
    }
    return best;
  }

  p2(turn, player, trickPlays) {
    let worst = null;
    for (let play = 0; play < this.num_groups; ++play) {
      if (this.played_ew[player][play] < this.ew[player][play]) {
        this.played_ew[player][play]++;
        const tricks = this.p3(turn + 1, 1 - player, [...trickPlays, play]);
        this.played_ew[player][play]--;
        if (worst === null || tricks < worst) worst = tricks;
      }
    }
    if (worst === null) worst = this.p3(turn + 1, 1 - player, [...trickPlays, -1]);
    return worst;
  }

  p3(turn, player, trickPlays) {
    if (this.is_void_ns(player)) {
      return this.p4(turn + 1, player, [...trickPlays, -1]);
    }
    let best = 0;
    let any = false;
    for (let play = 0; play < this.num_groups; ++play) {
      if (this.played_ns[player][play] < this.dealt_ns[player][play]) {
        this.played_ns[player][play]++;
        const tricks = this.p4(turn + 1, player, [...trickPlays, play]);
        this.played_ns[player][play]--;
        if (!any || tricks > best) {
          best = tricks;
          any = true;
        }
      }
    }
    return best;
  }

  p4(turn, player, trickPlays) {
    let worst = null;
    for (let play = 0; play < this.num_groups; ++play) {
      if (this.played_ew[player][play] < this.ew[player][play]) {
        this.played_ew[player][play]++;
        const tricks = this.p5(turn + 1, [...trickPlays, play]);
        this.played_ew[player][play]--;
        if (worst === null || tricks < worst) worst = tricks;
      }
    }
    if (worst === null) worst = this.p5(turn + 1, [...trickPlays, -1]);
    return worst;
  }

  p5(turn, trickPlays) {
    const is_ns_trick =
      (trickPlays[0] > trickPlays[1] && trickPlays[0] > trickPlays[3]) ||
      (trickPlays[2] > trickPlays[1] && trickPlays[2] > trickPlays[3]);
    return this.p1(turn) + (is_ns_trick ? 1 : 0);
  }
}

// Generates a handful of GENUINELY OPTIMAL candidate lines directly, via a
// fast ordinary minimax over one SEPARABLE objective (e.g. "maximize
// expected tricks" or "maximize P(making >= k tricks)"), instead of
// guessing candidate trick-target vectors from scratch and checking each
// one with LineChecker.feasible() (see LineSolver's own comment for why
// that blind guessing doesn't scale -- profiling KQT opposite 357 found
// ~320,000 distinct candidate vectors attempted, almost none of them
// duplicates of each other, so caching alone doesn't fix it). LineSolver
// seeds its search with these before falling back to its own from-scratch
// expansion, which is what actually fixes the performance problem: these
// seeds land at or very near the true Pareto frontier directly, so far
// less exploratory guessing is needed to fill in whatever they miss.
//
// Why this is valid despite not tracking multiple layouts explicitly like
// LineChecker does: for a SEPARABLE objective (a sum of one independent
// value per split, e.g. `prob[i] * tricks_i` or `prob[i] * (tricks_i>=k)`),
// the response the defense picks at any decision point only affects that
// split's OWN eventual contribution to the sum -- so once a response
// reveals which splits it's even consistent with, each of those splits'
// worst-case value can be decided independently of every other split,
// even though the recursion below still only explores one branch per
// DISTINCT candidate response (there are only num_groups of those, not
// one per split -- this is what keeps it fast). This can't, by itself,
// discover every non-dominated line (a weighted-sum scalarization only
// reaches the convex hull of the Pareto frontier) -- hence still needing
// LineSolver's own refinement afterward -- but it lands dramatically
// closer to the true frontier than starting from the origin.
//
// All currently-grouped splits at any recursion node have played out an
// IDENTICAL, shared history so far (the actual sequence of groups played
// is revealed information, common to every split not yet distinguished
// from it) -- so they've always won the exact same number of tricks up to
// that point, and only diverge once a defense response actually splits
// them into different branches. That means the recursion doesn't need to
// thread "tricks won so far" through as extra state at all: a split's
// final total is just whatever its own branch's leaf resolves to.
class LineSeeder {
  constructor(suit_combination) {
    this.num_groups = suit_combination.groups.length;
    this.dealt_ns = [suit_combination.groups.map((g) => g[0]), suit_combination.groups.map((g) => g[1])];
    this.dealt_ew = suit_combination.splits.map((tc) => [tc[0], tc[1]]);
    this.tricks_total = Math.max(sum(this.dealt_ns[0]), sum(this.dealt_ns[1]));
  }

  is_void_NS(player) {
    for (let play = 0; play < this.num_groups; ++play) {
      if (this.played_ns[player][play] < this.dealt_ns[player][play]) return false;
    }
    return true;
  }

  // Resets internal state either fresh (the whole hand, from the top) or
  // from a given mid-hand position -- shared by find_best_line (the static
  // table's use, always fresh) and evaluate_candidates (the interactive
  // view's use, always mid-hand). `start`, when given, is
  // `{turn, playedNs, playedEw}` describing exactly what's been played so
  // far (plus `trickPlays`, read directly by evaluate_candidates -- see
  // its own comment on p1_ for why the CURRENT trick's plays are threaded
  // as an explicit value rather than kept here as shared state);
  // playedNs/playedEw are cloned, never mutated in place, since the
  // interactive view keeps its own copy across calls.
  //
  // NOTE: this used to also memoize p1_-p4_ by (turn, played_ns,
  // played_ew), which was a meaningful speedup, but it produced two
  // separate confirmed-wrong results (KQT opposite 357 undershooting a
  // provably-achievable 54.84% down to 54.60%, and AT42 opposite 953
  // reporting a mathematically-impossible guaranteed 4.0 average tricks
  // for leading the ace, when the position's own static analysis shows
  // 0% chance of even reaching 4 tricks). The first was root-caused
  // (memoized p1_-p4_ calls skip re-executing the this.plays[]
  // assignment their loop body would have made, so a later, unmemoized
  // p5_ call reading this.plays[] for is_ns_trick could see stale values
  // left over from a different candidate's exploration -- fixed by
  // threading the current trick's plays as an explicit argument instead,
  // see p1_'s own comment) but that fix alone did NOT resolve the second
  // case, and the remaining cause wasn't found despite real effort.
  // Confirmed directly, twice, that removing the memoization entirely
  // (this method used to also reset this.memo, and p1_-p4_ used to check
  // it) makes both cases correct. Given how much scrutiny this searching
  // code specifically needs (it feeds recommendations shown directly to
  // the user with no independent verification, unlike LineSolver's own
  // seeding use of find_best_line, which is always re-checked against
  // LineChecker.feasible() before being trusted), plain unmemoized
  // recursion is the right tradeoff even though it's slower -- still
  // fast enough in practice (LineSeeder's own top comment has the
  // profiling), and provably correct beats fast-but-wrong here.
  reset_(start) {
    if (start) {
      this.played_ns = [start.playedNs[0].slice(), start.playedNs[1].slice()];
      this.played_ew = [start.playedEw[0].slice(), start.playedEw[1].slice()];
    } else {
      this.played_ns = [new Array(this.num_groups).fill(0), new Array(this.num_groups).fill(0)];
      this.played_ew = [new Array(this.num_groups).fill(0), new Array(this.num_groups).fill(0)];
    }
  }

  // valueFn(splitIdx, finalTricks) -> number, higher is better for
  // declarer. Returns a vector (one entry per split, indexed the same way
  // as SuitCombination.splits/LineChecker.dealt_ew) of the tricks achieved
  // by the single strategy that maximizes sum(valueFn(idx, tricks)).
  // `start` (optional): evaluate from a mid-hand position instead of the
  // top of the hand -- see reset_.
  find_best_line(valueFn, start) {
    this.reset_(start);
    this.valueFn = valueFn;
    const turn = start ? start.turn : 0;
    const liveSplits = start ? start.liveSplits : this.dealt_ew.map((ew, idx) => ({ idx, ew }));
    const result = this.p1_(liveSplits, turn);
    const vector = new Array(this.dealt_ew.length).fill(0);
    result.perSplit.forEach((tricks, idx) => (vector[idx] = tricks));
    return vector;
  }

  // For the interactive view: enumerates every LEGAL play at the given
  // decision point without picking a "best" one (the interactive user
  // picks), evaluating each candidate's continuation via the same
  // recursion p1_-p4_ use so the numbers are directly comparable to the
  // static table's. `position` is turn%4 (0/2 = North or South's own
  // choice, 1/3 = a defender's response). For position 2, returns null if
  // that hand is void (is_void_NS) -- there's no choice to show, the
  // caller should skip straight to that hand's forced play.
  //
  // Declarer candidates (position 0/2) come back as
  // `{group, player, perSplit}` -- perSplit is that choice's own
  // continuation, suitable for expected-tricks/guaranteed-tricks-style
  // aggregation. Defender candidates (position 1/3) come back as
  // `{group, legalFor}` (group === -1 for the void option) -- there's
  // nothing to recommend here, just which groups are legal given what's
  // still live, since the interactive user is recording what actually
  // gets shown, not choosing on the defense's behalf.
  evaluate_candidates(position, liveSplits, turn, player, valueFn, start) {
    this.reset_(start);
    this.valueFn = valueFn;
    const trickPlays = start && start.trickPlays ? start.trickPlays : [];
    const candidates = [];
    if (position === 0) {
      for (let play = 0; play < this.num_groups; ++play) {
        for (let p = 0; p < 2; ++p) {
          if (this.played_ns[p][play] < this.dealt_ns[p][play]) {
            this.played_ns[p][play]++;
            const child = this.p2_(liveSplits, turn + 1, p, [play]);
            this.played_ns[p][play]--;
            candidates.push({ group: play, player: p, perSplit: child.perSplit });
          }
        }
      }
    } else if (position === 2) {
      if (this.is_void_NS(player)) return null;
      for (let play = 0; play < this.num_groups; ++play) {
        if (this.played_ns[player][play] < this.dealt_ns[player][play]) {
          this.played_ns[player][play]++;
          const child = this.p4_(liveSplits, turn + 1, player, [...trickPlays, play]);
          this.played_ns[player][play]--;
          candidates.push({ group: play, player, perSplit: child.perSplit });
        }
      }
    } else {
      for (let play = 0; play < this.num_groups; ++play) {
        const remaining = liveSplits.filter((s) => s.ew[player][play] > this.played_ew[player][play]);
        if (remaining.length) candidates.push({ group: play, legalFor: remaining });
      }
      const voidSplits = liveSplits.filter((s) => sum(s.ew[player]) <= Math.floor(turn / 4));
      if (voidSplits.length) candidates.push({ group: -1, legalFor: voidSplits });
    }
    return candidates;
  }

  local_value_(liveSplits, perSplit) {
    let total = 0;
    for (const s of liveSplits) total += this.valueFn(s.idx, perSplit.get(s.idx));
    return total;
  }

  // `trickPlays`: the groups played so far THIS trick (0-3 entries so
  // far, -1 for a void discard), threaded as an explicit value rather
  // than read from shared mutable state -- p5_ needs the exact 4 plays of
  // the trick it's scoring. This used to be read from a shared
  // `this.plays[]` array instead, which broke under memoization (see
  // reset_'s own comment for the full story of why memoization was
  // removed here entirely) -- kept as an explicit argument even without
  // memoization since it's the correct, robust way to compute it
  // regardless.
  p1_(liveSplits, turn) {
    if (turn >= 4 * this.tricks_total) return { perSplit: new Map(liveSplits.map((s) => [s.idx, 0])) };
    let best = null;
    let bestValue = -Infinity;
    for (let play = 0; play < this.num_groups; ++play) {
      for (let player = 0; player < 2; ++player) {
        if (this.played_ns[player][play] < this.dealt_ns[player][play]) {
          this.played_ns[player][play]++;
          const child = this.p2_(liveSplits, turn + 1, player, [play]);
          this.played_ns[player][play]--;
          const value = this.local_value_(liveSplits, child.perSplit);
          if (value > bestValue) {
            bestValue = value;
            best = child;
          }
        }
      }
    }
    return best;
  }

  p2_(liveSplits, turn, player, trickPlays) {
    const branches = [];
    for (let play = 0; play < this.num_groups; ++play) {
      const remaining = liveSplits.filter((s) => s.ew[player][play] > this.played_ew[player][play]);
      if (remaining.length) {
        this.played_ew[player][play]++;
        branches.push({ splits: remaining, result: this.p3_(remaining, turn + 1, 1 - player, [...trickPlays, play]) });
        this.played_ew[player][play]--;
      }
    }
    const voidSplits = liveSplits.filter((s) => sum(s.ew[player]) <= Math.floor(turn / 4));
    if (voidSplits.length) {
      branches.push({ splits: voidSplits, result: this.p3_(voidSplits, turn + 1, 1 - player, [...trickPlays, -1]) });
    }
    return this.combine_(branches);
  }

  p3_(liveSplits, turn, player, trickPlays) {
    if (this.is_void_NS(player)) {
      return this.p4_(liveSplits, turn + 1, player, [...trickPlays, -1]);
    }
    let best = null;
    let bestValue = -Infinity;
    for (let play = 0; play < this.num_groups; ++play) {
      if (this.played_ns[player][play] < this.dealt_ns[player][play]) {
        this.played_ns[player][play]++;
        const child = this.p4_(liveSplits, turn + 1, player, [...trickPlays, play]);
        this.played_ns[player][play]--;
        const value = this.local_value_(liveSplits, child.perSplit);
        if (value > bestValue) {
          bestValue = value;
          best = child;
        }
      }
    }
    return best;
  }

  p4_(liveSplits, turn, player, trickPlays) {
    const branches = [];
    for (let play = 0; play < this.num_groups; ++play) {
      const remaining = liveSplits.filter((s) => s.ew[player][play] > this.played_ew[player][play]);
      if (remaining.length) {
        this.played_ew[player][play]++;
        branches.push({ splits: remaining, result: this.p5_(remaining, turn + 1, [...trickPlays, play]) });
        this.played_ew[player][play]--;
      }
    }
    const voidSplits = liveSplits.filter((s) => sum(s.ew[player]) <= Math.floor(turn / 4));
    if (voidSplits.length) {
      branches.push({ splits: voidSplits, result: this.p5_(voidSplits, turn + 1, [...trickPlays, -1]) });
    }
    return this.combine_(branches);
  }

  // The defense's response can differ per split (it's their hidden hand);
  // since the objective is separable, whichever LEGAL branch is worse for
  // a given split is independently the right one to charge that split
  // with, regardless of what's best for any other split.
  //
  // IMPORTANT: this reasoning, and therefore this whole class, is only
  // sound for a LINEAR valueFn (one where valueFn(idx, a+b) really does
  // equal "however a and b each separately contribute" -- concretely,
  // valueFn(idx, tricks) = prob[idx] * tricks, used throughout this file,
  // e.g. LineSolver.seed_from_weighted_objectives' expected-tricks
  // objective and suit_combo_tab.js's interactive-view recommendations).
  // valueFn AND local_value_ get evaluated at EVERY intermediate node on
  // whatever partial trick count that node's own subtree has produced SO
  // FAR (not yet including whatever the trick(s) before it already
  // contributed) -- for a linear valueFn this is fine, since maximizing
  // the partial sum at every step is exactly what maximizes the final
  // sum (this is the standard "optimal substructure" that makes greedy
  // step-by-step DP valid for an additive objective). It is NOT fine for
  // a non-linear valueFn like a threshold indicator
  // (prob[idx] * (tricks >= k ? 1 : 0)), because indicator(a+b >= k) is
  // NOT decomposable into indicator(a >= x) and indicator(b >= y)
  // evaluated separately at different points in the recursion -- the
  // check needs the FINAL total, not a partial one. Confirmed directly:
  // this is exactly why seed_from_weighted_objectives' "maximize
  // P(>=k)" objectives can produce a vector LineChecker.feasible()
  // rejects (root-caused via a minimal 2-split reproduction on KQT
  // opposite 357, tracing the exact node where two splits' own
  // genuinely-achievable-in-isolation values got merged into a jointly
  // impossible pair), while the linear "maximize expected tricks"
  // objective was verified feasible on every fixture including that same
  // pathological case. The static table's use of the threshold
  // objectives is safe regardless (see LineSolver.check_line -- every
  // seed is re-verified against feasible() before ever being trusted);
  // the interactive view in suit_combo_tab.js only ever uses the linear
  // objective, so it isn't exposed to this at all. Fixing combine_ itself
  // to handle non-linear objectives correctly would need it to track a
  // small set of possible (tricks, downstream-value) pairs per split
  // instead of a single number, deferring valueFn until the true root --
  // not attempted here since nothing currently needs a non-linear
  // objective to be exact, only fast-and-safely-gated.
  combine_(branches) {
    const best = new Map(); // idx -> {tricks, value}
    for (const branch of branches) {
      for (const s of branch.splits) {
        const tricks = branch.result.perSplit.get(s.idx);
        const value = this.valueFn(s.idx, tricks);
        const existing = best.get(s.idx);
        if (existing === undefined || value < existing.value) best.set(s.idx, { tricks, value });
      }
    }
    const perSplit = new Map();
    best.forEach((entry, idx) => perSplit.set(idx, entry.tricks));
    return { perSplit };
  }

  p5_(liveSplits, turn, trickPlays) {
    const is_ns_trick =
      (trickPlays[0] > trickPlays[1] && trickPlays[0] > trickPlays[3]) ||
      (trickPlays[2] > trickPlays[1] && trickPlays[2] > trickPlays[3]);
    const child = this.p1_(liveSplits, turn);
    if (!is_ns_trick) return child;
    const perSplit = new Map();
    child.perSplit.forEach((tricks, idx) => perSplit.set(idx, tricks + 1));
    return { perSplit };
  }
}

// Thrown by LineSolver.check_line once its time budget is exhausted --
// unwinds out of expand_single_combination_lines/expand_equal_target_lines
// /expand_all_lines uniformly (they call check_line from several different
// loop shapes) without threading an abort check through every call site.
class SuitComboSolveAbortedError extends Error {}

// Finds every "line" (a vector of per-split trick targets, one line = one
// strategy) on the Pareto frontier -- not dominated by any other feasible
// line (i.e. no other line achieves >= tricks against every split) --
// then narrows the DISPLAYED set to the best line for each of a small,
// fixed set of GOALS (maximize expected tricks, and maximize P(making >=
// k) for every k), mirroring real SuitPlay's own results table (one row
// per goal, not an exhaustive listing of the whole Pareto frontier).
//
// The two steps can't be collapsed into one: seed_from_weighted_
// objectives' own search (LineSeeder.find_best_line) is only SOUND for a
// linear objective (maximize expected tricks); its "maximize P(>=k)"
// seeds can come back outright infeasible for a fragmented combination
// (confirmed directly on JT543 opposite A2: seeding for P(>=3) alone
// produced a vector LineChecker.feasible() rejects) -- see LineSeeder.
// combine_'s own comment and IDEAS.md for the root cause. So "best line
// per goal" is instead computed POST HOC, by scanning the full,
// genuinely-achievable set expand_all_lines discovers (this can't inherit
// combine_'s flaw, since it only ever sums a FINAL, complete trick-target
// vector, never a partial one) -- the seeding step is still worth running
// first purely as a performance aid (it lands expand_all_lines' own
// hill-climbing near the true frontier immediately, rather than starting
// from the origin -- see expand_all_lines' own comment).
//
// Complexity is driven by num_groups (the search branches on "which group
// plays next" at every decision point), which in turn depends on how many
// distinct touching-same-owner runs the 13 ranks break into -- confirmed
// directly this can blow up badly even for two equal-length, equal-sized
// holdings: KQT opposite 234 (South's cards touching) is 6 groups, 24
// splits, ~1000 search nodes, done in ~30ms; KQT opposite 357 (South's
// cards scattered, so the outstanding cards between them can't merge
// either) is 11 groups, 96 splits, much slower. `timeBudgetMs` bounds the
// worst case -- see the `aborted` flag on the returned solver instance.
class LineSolver {
  constructor(checker, sc, timeBudgetMs = Infinity) {
    this.checker = checker;
    this.sc = sc;
    this.timeBudgetMs = timeBudgetMs;
    this.aborted = false;
  }

  // Runs LineSeeder with a handful of separable objectives -- see this
  // class's own top comment for why these are only a performance aid
  // here, not the actual source of the final displayed lines.
  seed_from_weighted_objectives() {
    const seeder = new LineSeeder(this.sc);
    const prob = this.sc.prob;
    const objectives = [(idx, tricks) => prob[idx] * tricks];
    for (let k = 1; k <= this.checker.tricks_total; ++k) {
      objectives.push((idx, tricks) => prob[idx] * (tricks >= k ? 1 : 0));
    }
    for (const valueFn of objectives) {
      const vector = seeder.find_best_line(valueFn);
      this.check_line(vector);
    }
  }

  // Finds each split's own independent best trick count directly via
  // SplitSolver (a single-layout minimax -- see its own comment) instead
  // of LineChecker.feasible()'s repeated multi-layout recursion: the two
  // are mathematically the same question when only one split has a
  // nonzero target (feasible() immediately filters every other split's
  // target out), but SplitSolver answers it in one pass instead of one
  // feasible() call per unit of trick count.
  expand_single_combination_lines() {
    const n = this.checker.dealt_ew.length;
    this.cap = new Array(n).fill(0);
    for (let idx = 0; idx < n; ++idx) {
      const solver = new SplitSolver(this.checker.num_groups, this.checker.dealt_ns, this.checker.dealt_ew[idx], this.checker.tricks_total);
      this.cap[idx] = solver.solve();
      if (this.cap[idx] > 0) {
        const line = new Array(n).fill(0);
        line[idx] = this.cap[idx];
        this.check_line(line);
      }
    }
  }

  expand_equal_target_lines() {
    const n = this.checker.dealt_ew.length;
    const line = new Array(n).fill(0);
    let expanded;
    do {
      expanded = false;
      for (let i = 0; i < n; ++i) {
        if (line[i] < this.cap[i]) {
          expanded = true;
          ++line[i];
        }
      }
    } while (expanded && this.check_line(line));
  }

  // Scans the full, verified-feasible `this.lines` for whichever ONE
  // achieves the highest sum(valueFn(idx, tricks)) -- a plain, one-time
  // arithmetic reduction over FINAL trick counts, so (unlike combine_)
  // there's no partial-value evaluation to be unsound about regardless of
  // whether valueFn is linear or a threshold.
  best_line_for_goal(valueFn) {
    let best = null;
    let bestValue = -Infinity;
    for (const line of this.lines) {
      let value = 0;
      for (let i = 0; i < line.length; ++i) value += valueFn(i, line[i]);
      if (value > bestValue) {
        bestValue = value;
        best = line;
      }
    }
    return best;
  }

  solve() {
    this.queue = [];
    this.fails = [];
    this.lines = [];
    this.tried = new Map();
    this.expansion_count = 0;
    this.aborted = false;
    this.truncated = false;
    this.startTime = performance.now();
    try {
      this.expand_single_combination_lines();
      this.seed_from_weighted_objectives();
      this.expand_equal_target_lines();
      this.expand_all_lines();
    } catch (e) {
      if (!(e instanceof SuitComboSolveAbortedError)) throw e;
      // this.lines already holds every line confirmed feasible before the
      // budget ran out -- each one is still a genuine, correct result,
      // the goal-scan below just runs over whatever was found so far.
    }
    // expand_all_lines' own budget cutoff (see `truncated`) dumps whatever
    // was still queued straight into this.lines, each only checked against
    // lines discovered BEFORE it -- so two of those dumped entries can
    // still mutually survive without either dominating the other cleanly.
    // Collapse back to a true Pareto frontier before the goal-scan below.
    const seen = new Set();
    this.lines = this.lines.filter((line) => {
      const key = line.join(",");
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
    this.lines = this.lines.filter(
      (line, i) =>
        !this.lines.some(
          (other, j) => j !== i && other.every((tricks, k) => tricks >= line[k]) && other.some((tricks, k) => tricks > line[k])
        )
    );

    // Narrow the full Pareto frontier down to one line per goal (see this
    // class's own top comment) -- every practically meaningful declarer
    // goal is expressible as either "maximize the average" or "maximize
    // the chance of making a specific number", so this is a complete-
    // enough picture without also showing every marginal variant the full
    // frontier above might still contain (confirmed directly: KQT
    // opposite 357's full frontier has 13 lines, of which only the first
    // couple actually differ from each other in a way a user would care
    // about -- exactly the "lines C through M are clearly inferior"
    // complaint this narrowing addresses).
    const prob = this.sc.prob;
    const keep = new Set();
    const expectedBest = this.best_line_for_goal((idx, tricks) => prob[idx] * tricks);
    if (expectedBest) keep.add(expectedBest);
    for (let k = 1; k <= this.checker.tricks_total; ++k) {
      const line = this.best_line_for_goal((idx, tricks) => (tricks >= k ? prob[idx] : 0));
      if (line) keep.add(line);
    }
    this.lines = [...keep];
    return this.lines;
  }

  expand_line_single_index(line, index) {
    if (line[index] == this.cap[index]) return false;
    const new_line = line.slice();
    new_line[index]++;
    for (const prev_line of this.lines) {
      if (prev_line.every((tricks, i) => tricks >= new_line[i])) new_line[index] = prev_line[index] + 1;
    }
    return new_line[index] <= this.cap[index] && this.check_line(new_line);
  }

  dominated(line) {
    for (const prev_line of this.lines) {
      if (prev_line.every((tricks, i) => tricks >= line[i])) return true;
    }
    return false;
  }

  expand_line(line) {
    let expanded = false;
    for (let i = 0; i < line.length; ++i) expanded |= this.expand_line_single_index(line, i);
    return expanded;
  }

  // Bounded rather than run-to-completion: for a highly fragmented
  // combination (many splits), this can keep discovering genuinely new,
  // non-dominated-but-marginal lines almost indefinitely. The practically
  // meaningful lines are already found directly and correctly by
  // seed_from_weighted_objectives before this ever runs; this pass exists
  // only to discover any EXTRA non-dominated lines beyond those (needed
  // so the post-hoc goal-scan in solve() has the full picture to search
  // over), so capping it trades a long tail of marginal variants for
  // reliably fast completion. Measured in check_line calls
  // (this.expansion_count), not outer-loop iterations -- one popped
  // line's expand_line() can itself trigger up to num_groups check_line
  // calls.
  static EXPAND_ALL_LINES_MAX_CHECK_LINE_CALLS = 5000;

  expand_all_lines() {
    const budgetStart = this.expansion_count;
    while (this.queue.length) {
      if (this.expansion_count - budgetStart >= LineSolver.EXPAND_ALL_LINES_MAX_CHECK_LINE_CALLS) {
        // Don't lose whatever's still queued -- every entry already passed
        // feasible() via check_line, so it's safe to fold directly into
        // the result; it just might not be fully "matured" to a locally
        // maximal point the way a completed pass would have made it.
        for (const line of this.queue) {
          if (!this.dominated(line)) this.lines.push(line);
        }
        this.truncated = true;
        return;
      }
      this.queue.sort((a, b) => sum(a) - sum(b));
      const line = this.queue.pop();
      if (!this.expand_line(line) && !this.dominated(line)) this.lines.push(line);
    }
  }

  check_line_(line) {
    for (const fail of this.fails) {
      if (line.every((tricks, i) => tricks >= fail[i])) return false;
    }
    if (this.checker.feasible(line)) {
      return true;
    }
    this.fails = this.fails.filter((fail) => fail.some((tricks, index) => tricks > line[index]));
    this.fails.push(line);
    return false;
  }

  check_line(line) {
    if (this.expansion_count % 256 === 0 && performance.now() - this.startTime > this.timeBudgetMs) {
      this.aborted = true;
      throw new SuitComboSolveAbortedError();
    }
    this.expansion_count++;
    // expand_all_lines' worklist can propose the exact same vector more
    // than once via different expansion paths -- a pure cache of an
    // already-checked vector's result can't change the answer, only skip
    // re-running feasible() on something already known.
    const key = line.join(",");
    const cached = this.tried.get(key);
    if (cached !== undefined) return cached;
    const rv = this.check_line_(line);
    this.tried.set(key, rv);
    if (rv) this.queue.push(line.slice(0));
    return rv;
  }
}

function format_percentage(value) {
  return (value * 100).toFixed(2) + "%";
}

function format_2dp(value) {
  return value.toFixed(2);
}

function expected_tricks(sc, lines) {
  return lines.map((line) => {
    let e = 0.0;
    for (let i = 0; i < sc.splits.length; ++i) e += sc.prob[i] * line[i];
    return e;
  });
}

// One entry per trick-count threshold that's actually informative (skips
// thresholds every line clears 100% of the time -- nothing to compare
// there): { label, values } where values[j] is line j's % chance of
// reaching that many tricks.
function guaranteed_tricks(sc, lines, min_tricks, max_tricks) {
  const rv = [];
  for (let tt = min_tricks; tt <= max_tricks; ++tt) {
    const label = tt == max_tricks ? `${tt} tricks` : `${tt}+ tricks`;
    let minp = 1.0;
    const values = [];
    for (let j = 0; j < lines.length; ++j) {
      let p = 0.0;
      for (let i = 0; i < sc.splits.length; ++i) {
        if (lines[j][i] >= tt) p += sc.prob[i];
      }
      if (p < minp) minp = p;
      values.push(p);
    }
    if (minp < 1.0 - 1e-6) rv.push({ label, values });
  }
  return rv;
}

// For each line, returns its opening lead (for the results table's own
// cell) plus the whole strategy tree (for a tooltip covering every trick,
// not just the first -- rendering that tree into text/HTML is a display
// concern, so it's left to the caller, e.g. suit_combo_tab.js).
function line_narratives(sc, lines) {
  const lt = new LineTree(sc);
  return lines.map((line) => {
    const tree = lt.tree_for_line(line);
    // A line with no relevant tricks at all shouldn't occur in practice
    // (LineSolver only ever proposes lines that target at least one trick),
    // but guard rather than throw if it ever does.
    if (!tree || tree.type !== "lead") return { leadCard: "--", leadPlayer: 1, tree: null };
    return {
      leadCard: sc.group_to_card(tree.group),
      leadPlayer: tree.player, // 0 = North, 1 = South
      tree,
    };
  });
}

// Walks a Line's own tree (from line_narratives, same shape LineTree
// builds) down the EXACT sequence of groups actually played so far in an
// interactive session (`plays[0..uptoTurn-1]`, -1 for a void discard --
// the same encoding the interactive session already records), returning
// the node at the current position, or `null` once the actual play has
// departed from every branch this Line's tree anticipated (the user
// choosing a different card than the Line recommends, or a defender
// showing a card the Line's own tree never explored for THIS trick
// target). Used to decide which single card, if any, the currently
// selected Line recommends next (see suit_combo_tab.js) -- once null, the
// Line simply has no opinion at this position rather than guessing.
// Returns the tree node at `uptoTurn`, `null` if the actual play has
// departed from every branch this Line's tree anticipated (a genuine
// off-tree event), or the string "secured" if the tree itself ended
// EARLY, before uptoTurn -- LineTree.check_p1 returns null once every
// still-relevant split's own target has already been met (see its own
// comment: "no more relevant tricks -- the rest play out automatically"),
// which means this Line's whole goal is already guaranteed no matter what
// happens next, not that the Line has nothing to say. Distinguishing the
// two matters for the caller's own message (see scRecommendedPlay) --
// confirmed directly this is a real, reachable case, not a rare edge
// case: AT42 opposite 953's own top line secures its target after just
// two tricks along a perfectly plausible defensive sequence, while two
// more tricks of the hand remain to be played out.
function lineTreeAt(tree, plays, uptoTurn) {
  let node = tree;
  for (let turn = 0; turn < uptoTurn; ++turn) {
    if (node === null) return "secured";
    const played = plays[turn];
    // NS's second card being void (turn%4===2) is the one case LineTree
    // itself doesn't represent as a node at all -- check_p3 transparently
    // defers straight to check_p4 (see its own comment) -- so a void
    // there consumes no tree node; every other turn always corresponds
    // to exactly one node.
    if (turn % 4 === 2 && played === -1) continue;
    if (node.type === "lead") {
      if (played !== node.group) return null;
      node = node.next;
    } else {
      const branch = node.branches.find((b) => (b.void ? played === -1 : played === b.group));
      if (!branch) return null;
      node = branch.next;
    }
  }
  return node === null ? "secured" : node;
}
