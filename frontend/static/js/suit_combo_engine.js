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
// hanging. Dropped entirely: the original's own DOM-rendering code
// (AnalysisResult.make_row) and its single-page app state/URL/init wiring
// (state, do_analysis, display, analyze, refilter, init) -- this app
// builds its own UI around the engine classes/functions below instead
// (see suit_combo_tab.js).

function cards_from_string(str) {
  if (str == "none" || !str) return new Set();
  return new Set(Array.from(str.toUpperCase()).map((ch) => "23456789TJQKA".indexOf(ch)));
}

function cards_to_string(cards) {
  if (!cards.length) return "";
  return [...cards].sort((x, y) => y - x).map((c) => "23456789TJQKA"[c]).join("");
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

// Thrown by LineSolver.check_line once its time budget is exhausted --
// unwinds out of expand_single_combination_lines/expand_equal_target_lines
// /expand_all_lines uniformly (they call check_line from several different
// loop shapes) without threading an abort check through every call site.
class SuitComboSolveAbortedError extends Error {}

// Finds every "line" (a vector of per-split trick targets, one line = one
// strategy) on the Pareto frontier -- not dominated by any other feasible
// line (i.e. no other line achieves >= tricks against every split). This
// is what surfaces the real "safety play vs. greedy line" tradeoff a
// single best-average-tricks number would hide.
//
// Complexity is driven by num_groups (the search branches on "which group
// plays next" at every decision point), which in turn depends on how many
// distinct touching-same-owner runs the 13 ranks break into -- confirmed
// directly this can blow up badly even for two equal-length, equal-sized
// holdings: KQT opposite 234 (South's cards touching) is 6 groups, 24
// splits, ~1000 search nodes, done in ~30ms; KQT opposite 357 (South's
// cards scattered, so the outstanding cards between them can't merge
// either) is 11 groups, 96 splits, still hadn't finished after 168,795
// search nodes and 5 full seconds. `timeBudgetMs` bounds the worst case --
// see the `aborted` flag on the returned solver instance.
class LineSolver {
  constructor(checker, timeBudgetMs = Infinity) {
    this.checker = checker;
    this.timeBudgetMs = timeBudgetMs;
    this.aborted = false;
  }

  expand_single_combination_lines() {
    const n = this.checker.dealt_ew.length;
    this.cap = new Array(n).fill(0);
    for (let idx = 0; idx < n; ++idx) {
      const line = new Array(n).fill(0);
      do {
        line[idx]++;
      } while (this.check_line(line));
      this.cap[idx] = line[idx] - 1;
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

  solve() {
    this.queue = [];
    this.fails = [];
    this.lines = [];
    this.expansion_count = 0;
    this.aborted = false;
    this.startTime = performance.now();
    try {
      this.expand_single_combination_lines();
      this.expand_equal_target_lines();
      this.expand_all_lines();
    } catch (e) {
      if (!(e instanceof SuitComboSolveAbortedError)) throw e;
      // this.lines already holds every line confirmed feasible before the
      // budget ran out -- each one is still a genuine, correct result, the
      // search just may not have found EVERY Pareto-optimal line yet (the
      // caller shows `aborted` as a warning rather than silently presenting
      // this as the complete frontier).
    }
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

  expand_all_lines() {
    while (this.queue.length) {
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
    const rv = this.check_line_(line);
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
