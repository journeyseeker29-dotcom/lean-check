/-
stepfind: which proof steps of a Lean file does ONE existing library lemma already close?

  lake env lean --run StepFind.lean <File.lean> [--budget <seconds>] [--narrow] [--near <n>] [--also <Mod,Mod,..>] [--log <path>]

The file is elaborated once, with its own imports plus `import Mathlib` (unless `--narrow`, or Mathlib's
built files are not there) plus the modules of `--also` plus at most `--near` (default 40) project modules
that the file does not import: the modules `Root.P` for the Mathlib modules `Mathlib.P` which the file imports
or whose declarations its text names. Lake sets those up under a time limit; if it cannot, they are left out
and a line says so. For every proof block that closes one goal
(a `by` block of two or more lines, a bullet, a declaration body, the last three or more lines of a
block, a proof term of two or more lines) the library search of `exact?` runs on the goal as it stood
at the start of the block, in the environment as it was BEFORE the declaration (so neither the
declaration itself nor a later one can be the answer).

A hit is printed only when the proof term Lean built type-checks and its printed form elaborates again
against the goal. Left out: hits that are only an assumption / `rfl` / `trivial`, and hits whose lemma
the source proof of that step already uses.

Output: one line per hit and one summary line; everything else goes to the log file.
Exit codes: 0 ran (with or without hits), 2 refused (bad arguments, file unreadable, header or imports
do not load). A file with elaboration errors is not refused: the steps of the commands with errors are
skipped and counted.
-/
import Lean

open Lean Elab Meta

namespace StepFind

/-- One proof step to try. -/
structure Cand where
  kind  : String
  a     : Nat
  b     : Nat
  ctx   : ContextInfo
  lctx  : LocalContext := {}
  mctx  : MetavarContext
  goal? : Option MVarId := none
  expr? : Option Expr := none
  cmd   : Nat := 0

inductive Outcome where
  | hit (lem : Name) (term : String) (origin : String) (needs : String)
  | unprinted (lem : Name) (term : String)
  | trivial (what : String)
  | same (lem : Name)
  | nothing
  | timeout
  | data
  | skip (why : String)

def firstLine (s : String) : String :=
  (s.splitOn "\n").headD ""

def origRange? (stx : Syntax) : Option (Nat × Nat) :=
  match stx.getHeadInfo, stx.getTailInfo with
  | .original _ p _ _, .original _ _ _ e => some (p.byteIdx, e.byteIdx)
  | _, _ => none

partial def tacticNode? : InfoTree → Option TacticInfo
  | .context _ t => tacticNode? t
  | .node (.ofTacticInfo ti) _ => some ti
  | _ => none

def isSeqKind (k : SyntaxNodeKind) : Bool :=
  k == ``Lean.Parser.Tactic.tacticSeq1Indented || k == ``Lean.Parser.Tactic.tacticSeqBracketed

/-- Source range of a tactic block. A block that a macro rebuilt has no range of its own: then it is the range from its
first to its last tactic, when all of them are source text (the goal before the block is the goal before the first). -/
def seqRange? (ti : TacticInfo) (cs : PersistentArray InfoTree) : Option (Nat × Nat) :=
  match origRange? ti.stx with
  | some r => some r
  | none =>
    let rs := cs.toList.filterMap fun c => (tacticNode? c).map fun ci => origRange? ci.stx
    match rs.head?, rs.getLast? with
    | some (some (a, _)), some (some (_, b)) => if rs.all (·.isSome) && a < b then some (a, b) else none
    | _, _ => none

partial def firstLeaf : Syntax → Option Syntax
  | .node _ _ args => args.findSome? firstLeaf
  | .missing => none
  | s => some s

def headAtom (s : Syntax) : String :=
  match firstLeaf s with
  | some (.atom _ v) => v
  | _ => ""

/-- What the source says about a tactic block: number of tactics, first word, and whether it proves a local fact
(`have`, `obtain`, `suffices`, `replace`, a `calc` step). -/
structure SeqInfo where
  tactics : Nat
  head    : String
  isHave  : Bool

def haveWords : List String := ["have", "obtain", "suffices", "replace", "haveI", "rsuffices"]

def ownedByHave (anc : List Syntax) : Bool := Id.run do
  let (.cons _ (.cons b rest)) := anc | return false
  unless b.isOfKind ``Lean.Parser.Term.byTactic do return false
  let e := b.getTailPos?
  if e.isNone then return false
  let mut fuel := 8
  for x in rest do
    if fuel == 0 || isSeqKind x.getKind then return false
    fuel := fuel - 1
    let k := x.getKind
    if k == ``Lean.calcStep || k == ``Lean.calcFirstStep then return x.getTailPos? == e
    if haveWords.contains (headAtom x) then
      if k == ``Lean.Parser.Term.have then return x[2].getTailPos? == e
      return x.getArgs.any (·.getTailPos? == e)
  return false

partial def seqTable (stx : Syntax) (anc : List Syntax) (acc : Std.HashMap (Nat × Nat) SeqInfo) :
    Std.HashMap (Nat × Nat) SeqInfo :=
  match stx with
  | .node _ k args =>
    let acc := if isSeqKind k then
        match origRange? stx with
        | some r =>
          let tacs := if k == ``Lean.Parser.Tactic.tacticSeq1Indented then stx[0].getSepArgs else stx[1].getSepArgs
          acc.insert r { tactics := tacs.size, head := headAtom stx, isHave := ownedByHave anc }
        | none => acc
      else acc
    args.foldl (fun acc c => seqTable c (stx :: anc) acc) acc
  | _ => acc

/-- One-line blocks of one such tactic are not steps worth a search. -/
def plainWords : List String :=
  ["exact", "rfl", "assumption", "trivial", "omega", "positivity", "linarith", "nlinarith", "ring", "ring_nf", "decide",
   "simp", "simp_all", "aesop", "gcongr", "fun_prop", "measurability", "continuity", "infer_instance", "tauto", "grind",
   "exact_mod_cast", "norm_cast", "push_cast", "norm_num", "apply", "refine", "bound", "field_simp", "abel", "module",
   "order", "contradiction", "exact?", "constructor", "intro", "congr", "ext", "funext", "exists", "use", "lia", "cutsat"]

def termKindOk (stx : Syntax) : Bool :=
  let k := stx.getKind
  !stx.isIdent && !stx.isAtom &&
  k != ``Lean.Parser.Term.byTactic && k != ``Lean.Parser.Term.paren &&
  k != ``Lean.Parser.Term.typeAscription && k != ``Lean.Parser.Term.syntheticHole &&
  k != ``Lean.Parser.Term.hole &&
  (stx.find? fun s => s.isOfKind ``Lean.Parser.Term.syntheticHole).isNone

/-- All candidate steps of one command's info tree. -/
partial def collect (cmd : Nat) (envB : Environment) (ctx? : Option ContextInfo) (t : InfoTree)
    (acc : Array Cand) : Array Cand :=
  match t with
  | .context i t => collect cmd envB (i.mergeIntoOuter? ctx?) t acc
  | .hole _ => acc
  | .node i cs => Id.run do
    let mut acc := acc
    if let some ctx0 := ctx? then
      let ctx : ContextInfo := { ctx0 with env := envB }
      match i with
      | .ofTacticInfo ti =>
        if isSeqKind ti.stx.getKind && ti.goalsAfter.isEmpty then
          match ti.goalsBefore, seqRange? ti cs with
          | [g], some (a, b) =>
            acc := acc.push { kind := "step", a, b, ctx, mctx := ti.mctxBefore, goal? := some g, cmd }
            let mut k := 0
            for c in cs do
              if let some ci := tacticNode? c then
                if let some (a', _) := origRange? ci.stx then
                  if k > 0 && a' > a then
                    if let [g'] := ci.goalsBefore then
                      acc := acc.push
                        { kind := "tail", a := a', b, ctx, mctx := ci.mctxBefore, goal? := some g', cmd }
                  k := k + 1
          | _, _ => pure ()
      | .ofTermInfo ti =>
        if !ti.isBinder && termKindOk ti.stx then
          if let some (a, b) := origRange? ti.stx then
            acc := acc.push
              { kind := "term", a, b, ctx, lctx := ti.lctx, mctx := ctx.mctx, expr? := some ti.expr, cmd }
      | _ => pure ()
    let ctx' := i.updateContext? ctx?
    for c in cs do
      acc := collect cmd envB ctx' c acc
    return acc

/-- For `--trace`: every tactic block the info trees know, with what made it a step or not. -/
partial def traceTree (depth : Nat) (hasCtx : Bool) (t : InfoTree) (acc : Array String) : Array String :=
  match t with
  | .context _ t => traceTree depth true t acc
  | .hole _ => acc.push s!"trace {depth} HOLE"
  | .node i cs => Id.run do
    let mut acc := acc
    if let .ofTacticInfo ti := i then
      acc := acc.push s!"trace {depth} {ti.stx.getKind} range {origRange? ti.stx} / {seqRange? ti cs} before {ti.goalsBefore.length} after {ti.goalsAfter.length} ctx {hasCtx}"
    for c in cs do
      acc := traceTree (depth + 1) hasCtx c acc
    return acc

/-- Source range of the body of the (first) declaration of a command: the tactic block after `by`, or the term. -/
def bodyRange? (cmd : Syntax) : Option (Nat × Nat) := do
  let v ← cmd.find? (·.isOfKind ``Lean.Parser.Command.declValSimple)
  let body := v[1]
  let body := if body.isOfKind ``Lean.Parser.Term.byTactic then body[1] else body
  origRange? body

def wrappers : List (Name × Nat) :=
  [(``Iff.mp, 2), (``Iff.mpr, 2), (``Iff.symm, 2), (``Eq.symm, 3), (``Ne.symm, 3), (``HEq.symm, 4),
   (``Eq.mp, 3), (``Eq.mpr, 3), (``id, 1)]

/-- The library lemma at the head of a proof term; `none` when the head is a local hypothesis. -/
partial def headLemma (e : Expr) : Option Name :=
  match e.consumeMData with
  | .lam _ _ b _ => headLemma b
  | .letE _ _ _ b _ => headLemma b
  | e =>
    match e.getAppFn.consumeMData with
    | .const n _ =>
      match wrappers.lookup n with
      | some idx =>
        match e.getAppArgs[idx]? with
        | some x => headLemma x
        | none => some n
      | none => some n
    | _ => none

def trivialNames : List Name :=
  [``rfl, ``Eq.refl, ``HEq.rfl, ``HEq.refl, ``Iff.rfl, ``Iff.refl, ``trivial, ``True.intro,
   `le_refl, `le_rfl, ``Nat.le_refl, `le_of_eq, `ge_of_eq, `Eq.le, `Eq.ge, ``absurd, ``False.elim,
   ``And.intro, ``Exists.intro, ``Or.inl, ``Or.inr, ``Subtype.property, ``And.left, ``And.right]

def rflNames : List Name :=
  [``rfl, ``Eq.refl, ``HEq.rfl, ``HEq.refl, ``Iff.rfl, ``Iff.refl, ``of_decide_eq_true, ``trivial, ``True.intro,
   ``Nat.le_refl, `le_refl, `le_rfl]

/-- The proof arguments of the lemma at the head of a proof term (through `Iff.mp`, `Eq.symm` and the like). -/
partial def spineProofArgs (e : Expr) : MetaM (Array Expr) := do
  let e := e.consumeMData
  let args := e.getAppArgs
  match e.getAppFn.consumeMData with
  | .const n _ =>
    match wrappers.lookup n with
    | some idx =>
      match args[idx]? with
      | some x => return (← spineProofArgs x) ++ (← (args.extract (idx + 1) args.size).filterM isProof)
      | none => args.filterM isProof
    | none => args.filterM isProof
  | _ => args.filterM isProof

/-- A hit whose only proof arguments are `rfl` is a computation in disguise, not a library fact about the step. -/
def onlyRflArgs (p : Expr) : MetaM Bool :=
  lambdaTelescope p fun _ body => do
    let ps ← spineProofArgs body
    return !ps.isEmpty && ps.all fun a =>
      match a.consumeMData.getAppFn.consumeMData with
      | .const n _ => rflNames.contains n
      | _ => false

/-- Modules whose declarations the file can use with its own imports. -/
def narrowModules (env : Environment) (direct : Array Import) : NameSet := Id.run do
  let mut seen : NameSet := {}
  let mut todo : Array Name := direct.map (·.module)
  let mut fuel := 10000000
  while !todo.isEmpty && fuel > 0 do
    fuel := fuel - 1
    let m := todo.back!
    todo := todo.pop
    if seen.contains m then continue
    seen := seen.insert m
    if let some idx := env.getModuleIdx? m then
      if let some md := env.header.moduleData[idx.toNat]? then
        for i in md.imports do
          if i.isExported then todo := todo.push i.module
  return seen

/-- Library search on a proposition `ty` in the current local context. -/
def searchGoal (ty : Expr) (oldProof : MetaM Expr) (narrow : NameSet) : MetaM Outcome := do
  if ty.hasExprMVar then return .skip "the goal has metavariables"
  if ty.hasSorry then return .skip "the goal contains sorry"
  unless (← isProp ty) do return .data
  let cap := (← readThe Core.Context).maxHeartbeats
  let start ← IO.getNumHeartbeats
  let m ← mkFreshExprMVar (some ty)
  let (_, g) ← m.mvarId!.intros
  let r ← g.withContext do LibrarySearch.librarySearch g (includeStar := false)
  if r.isSome then
    let used := (← IO.getNumHeartbeats) - start
    return if used * 10 ≥ cap * 8 then .timeout else .nothing
  let p := (← instantiateMVars m).headBeta.eta
  if p.hasExprMVar || p.hasSorry then return .skip "the proof found is incomplete"
  let some lem := headLemma p | return .trivial "assumption"
  if trivialNames.contains lem then return .trivial lem.toString
  if (← onlyRflArgs p) then return .trivial s!"{lem} applied to rfl only"
  Meta.check p
  unless (← isDefEq (← inferType p) ty) do return .skip "the proof found has another type"
  let old ← try oldProof catch _ => pure (mkConst `StepFind.unknown)
  if old.getUsedConstantsAsSet.contains lem then return .same lem
  let s := (← ppExpr p).pretty 100000
  let again ← try
      match Parser.runParserCategory (← getEnv) `term s with
      | .error _ => pure false
      | .ok stx =>
        let e ← Term.TermElabM.run' <| Term.withoutErrToSorry do
          let e ← Term.elabTermEnsuringType stx (some ty)
          Term.synthesizeSyntheticMVarsNoPostponing
          instantiateMVars e
        pure (!e.hasExprMVar && !e.hasSorry)
    catch _ => pure false
  unless again do return .unprinted lem s
  let env ← getEnv
  match env.getModuleIdxFor? lem with
  | some idx =>
    let modName := env.header.moduleNames[idx.toNat]?.getD .anonymous
    let needs := if narrow.contains modName then "" else s!"import {modName}"
    return .hit lem s modName.toString needs
  | none =>
    let line := match (← findDeclarationRanges? lem) with
      | some r => s!" line {r.range.pos.line}"
      | none => ""
    return .hit lem s s!"this file{line}" ""

/-- One candidate, under a cap of `capK` thousand heartbeats. Every failure is an outcome, never an exception. -/
def runCand (c : Cand) (capK : Nat) (narrow : NameSet) : IO Outcome := do
  let ctx : ContextInfo := { c.ctx with mctx := c.mctx }
  try
    ctx.runMetaM c.lctx <|
      withTheReader Core.Context (fun k => { k with maxHeartbeats := capK * 1000 }) do
        match c.goal? with
        | some g =>
          if ((← getMCtx).findDecl? g).isNone then return .skip "the goal is not known"
          if (← g.isAssigned) then return .skip "the goal is assigned already"
          g.withContext do
            let ty ← instantiateMVars (← g.getType)
            searchGoal ty (withMCtx c.ctx.mctx (instantiateMVars (mkMVar g))) narrow
        | none =>
          let some e := c.expr? | return .skip "no term"
          let e ← instantiateMVars e
          let ty ← instantiateMVars (← inferType e)
          searchGoal ty (pure e) narrow
  catch e =>
    let msg := toString e
    if msg.contains "maxHeartbeats" || msg.contains "heartbeats" then return .timeout
    return .skip ("error: " ++ firstLine msg)

structure Args where
  file   : String := ""
  budget : Nat := 60
  narrow : Bool := false
  also   : Array Name := #[]
  log    : String := ""
  trace  : Bool := false
  near   : Nat := 40

def toName (s : String) : Name :=
  (s.splitOn ".").foldl (fun n c => Name.str n c) .anonymous

partial def parseArgs (a : Args) : List String → Except String Args
  | [] => if a.file.isEmpty then .error "no file given" else .ok a
  | "--budget" :: v :: r =>
    match v.toNat? with
    | some n => parseArgs { a with budget := n } r
    | none => .error s!"--budget wants a number of seconds, got {v}"
  | "--narrow" :: r => parseArgs { a with narrow := true } r
  | "--trace" :: r => parseArgs { a with trace := true } r
  | "--near" :: v :: r =>
    match v.toNat? with
    | some n => parseArgs { a with near := n } r
    | none => .error s!"--near wants a number of modules, got {v}"
  | "--also" :: v :: r =>
    parseArgs { a with also := a.also ++ ((v.splitOn ",").filter (· ≠ "")).toArray.map toName } r
  | "--log" :: v :: r => parseArgs { a with log := v } r
  | x :: r =>
    if x.startsWith "--" then .error s!"unknown option {x}"
    else if a.file.isEmpty then parseArgs { a with file := x } r
    else .error s!"a second file was given: {x}"

def refuse (msg : String) : IO UInt32 := do
  IO.println s!"stepfind: REFUSED: {msg}"
  return 2

/-- Module name of a source path relative to the working directory. -/
def moduleOfPath (p : String) : Name :=
  let p := (p.splitOn ".lean").headD p
  let parts := (p.splitOn "/").filter fun s => s ≠ "" && s ≠ "."
  parts.foldl (fun n c => Name.str n c) .anonymous

def secs (ms : Nat) : String :=
  s!"{ms / 1000}.{(ms % 1000) / 100}"

def kindRank : String → Nat
  | "have" => 0
  | "decl" => 1
  | "step" => 2
  | "term" => 3
  | _ => 4

/-- Identifier-like words of a text: letters, digits, `_`, `'` and inner dots. -/
def identWords (s : String) : Array String := Id.run do
  let mut out : Array String := #[]
  let mut cur := ""
  let mut dot := false
  for c in s.toList do
    if c.isAlphanum || c == '_' || c == '\'' then
      if dot then cur := cur.push '.'
      dot := false
      cur := cur.push c
    else if c == '.' && !cur.isEmpty && !dot then
      dot := true
    else
      if !cur.isEmpty then out := out.push cur
      cur := ""
      dot := false
  if !cur.isEmpty then out := out.push cur
  return out

def modFile (m : Name) : String :=
  "/".intercalate (m.components.map (·.toString)) ++ ".lean"

/-- The project modules a source file imports, read from its text. -/
def importsOfFile (path : String) (root : String) : IO (Array Name) := do
  let txt ← try IO.FS.readFile path catch _ => return #[]
  let mut out : Array Name := #[]
  for line in (txt.splitOn "\n").take 300 do
    unless (line.splitOn "import ").length > 1 do continue
    let ws := identWords line
    for i in [0:3] do
      if ws[i]? == some "import" then
        if let some m := ws[i + 1]? then
          if m.startsWith (root ++ ".") then out := out.push (toName m)
  return out

/-- Does module `m` import `target` (through project modules)? Unknown counts as yes. -/
partial def reaches (root : String) (target : Name) (m : Name) :
    StateT (Std.HashMap Name Bool × Nat) IO Bool := do
  if m == target then return true
  let (memo, fuel) ← get
  if let some b := memo[m]? then return b
  if fuel == 0 then return true
  set (memo.insert m false, fuel - 1)
  let mut r := false
  for i in (← importsOfFile (modFile m) root) do
    if (← reaches root target i) then
      r := true
      break
  modify fun (memo, fuel) => (memo.insert m r, fuel)
  return r

/-- Project modules that are not imported but likely hold a lemma for this file: the modules `Root.P` for the Mathlib
modules `Mathlib.P` that the file imports or whose declarations its text names. Most named first, at most `cap`,
never one that imports the file itself. The answer is one fresh string (names separated by blanks). -/
def nearModules (env : Environment) (input : String) (own : Array Import) (mainModule : Name) (cap : Nat) :
    IO String := do
  let root := mainModule.getRoot
  if root.isAnonymous || root == `Mathlib then return ""
  let mut opens : Array Name := #[.anonymous]
  for line in input.splitOn "\n" do
    let lw := identWords line
    if lw[0]? == some "open" || lw[0]? == some "namespace" then
      for w in lw.toList.drop 1 do
        unless w == "in" || w == "scoped" || w == "hiding" || w == "renaming" do
          opens := opens.push (toName w)
  let mut score : Std.HashMap Name Nat := {}
  for i in own do
    if i.module.getRoot == `Mathlib then
      score := score.insert (i.module.replacePrefix `Mathlib root) 1000
  let mut seenW : Std.HashSet String := {}
  for w in identWords input do
    if w.length < 4 || seenW.contains w then continue
    seenW := seenW.insert w
    for ns in opens do
      let n := ns ++ toName w
      if env.contains n then
        if let some idx := env.getModuleIdxFor? n then
          let m := env.header.moduleNames[idx.toNat]?.getD .anonymous
          if m.getRoot == `Mathlib then
            let mir := m.replacePrefix `Mathlib root
            score := score.insert mir (score.getD mir 0 + 1)
        break
  let mut cands : Array (String × Nat) := #[]
  for (m, k) in score.toList do
    if m == mainModule || own.any (·.module == m) then continue
    if ← System.FilePath.pathExists (modFile m) then cands := cands.push (m.toString, k)
  cands := cands.qsort fun x y => x.2 > y.2 || (x.2 == y.2 && x.1 < y.1)
  let mut out := ""
  let mut n := 0
  let mut st : Std.HashMap Name Bool × Nat := ({}, 4000)
  for (m, _) in cands do
    if n ≥ cap then break
    let (r, st') ← (reaches root.toString mainModule (toName m)).run st
    st := st'
    unless r do
      out := out ++ m ++ " "
      n := n + 1
  return out

/-- `lake setup-file`, with a header that names more imports when `hdr?` is given. -/
def lakeSetup (file : String) (hdr? : Option ModuleHeader) (limit : Nat) : IO (Except String ModuleSetup) := do
  let largs := match hdr? with
    | none => #["setup-file", file]
    | some h => #["setup-file", file, (toJson h).compress]
  let out ← try IO.Process.output { cmd := "timeout", args := #["-k", "5", toString limit, "lake"] ++ largs }
    catch e => return .error s!"lake setup-file could not start: {e}"
  if out.exitCode != 0 then
    let tail := " | ".intercalate (((out.stderr.splitOn "\n").filter (· ≠ "")).reverse.take 4).reverse
    return .error s!"lake setup-file failed (exit {out.exitCode}): {tail}"
  let some js := ((out.stdout.splitOn "\n").filter (·.startsWith "{")).getLast?
    | return .error "lake setup-file printed no setup"
  match Json.parse js >>= fromJson? (α := ModuleSetup) with
  | .ok s => return .ok s
  | .error e => return .error s!"the setup of lake setup-file is unreadable: {e}"

unsafe def run (args : List String) : IO UInt32 := do
  let t0 ← IO.monoMsNow
  let a ← match parseArgs {} args with
    | .ok a => pure a
    | .error e => return (← refuse s!"{e}; usage: lean --run StepFind.lean <File.lean> [--budget <seconds>] [--narrow] [--near <n>] [--also <Mod,..>] [--log <path>]")
  let input ← try IO.FS.readFile a.file catch e => return (← refuse s!"cannot read {a.file}: {e}")
  enableInitializersExecution
  initSearchPath (← findSysroot)
  let inputCtx := Parser.mkInputContext input a.file
  let fm := inputCtx.fileMap
  let (headerStx, parserState, hmsgs) ← Parser.parseHeader inputCtx
  let header : Lean.Elab.HeaderSyntax := headerStx
  if hmsgs.hasErrors then return (← refuse "the header of the file does not parse")
  let own := header.imports
  let extra : Array Import := a.also.filterMap fun m =>
    if own.any (·.module == m) then none else some { module := m, isExported := false }
  -- what Lake knows about the file: where the built files of its imports are
  let inLake := (← System.FilePath.pathExists "lakefile.toml") || (← System.FilePath.pathExists "lakefile.lean")
  let mut setup? : Option ModuleSetup := none
  if inLake then
    let hdr? : Option ModuleHeader :=
      if extra.isEmpty then none else some { imports := own ++ extra, isModule := header.isModule }
    match ← lakeSetup a.file hdr? 1200 with
    | .ok s => setup? := some s
    | .error e => return (← refuse e)
  let mainModule := match setup? with
    | some s => s.name
    | none => moduleOfPath a.file
  let mut wide := false
  if !a.narrow && !own.any (·.module == `Mathlib) then
    let found ← try
        let _ ← findOLean `Mathlib
        pure true
      catch _ => pure false
    wide := found
  let mathlibImport : Array Import := if wide then #[{ module := `Mathlib, isExported := false }] else #[]
  -- project modules near the file that it does not import: found with Mathlib's names, set up by Lake under a time limit
  let setup0? := setup?
  let mut near : Array Import := #[]
  let mut notes : Array String := #[]
  if wide && inLake && a.near > 0 then
    let found ← try
        let envA ← importModules mathlibImport {} (loadExts := false) (level := .exported)
        try nearModules envA input (own ++ extra) mainModule a.near finally envA.freeRegions
      catch e => do
        notes := notes.push ("stepfind: nearby modules not looked for: " ++ firstLine (toString e))
        pure ""
    let mods := ((found.splitOn " ").filter (· ≠ "")).toArray.map toName
    unless mods.isEmpty do
      let more : Array Import := mods.map fun m => { module := m, isExported := false }
      let hdr : ModuleHeader := { imports := own ++ extra ++ more, isModule := header.isModule }
      match ← lakeSetup a.file (some hdr) (max 20 (a.budget / 2)) with
      | .ok s =>
        setup? := some s
        near := more
      | .error e => notes := notes.push s!"stepfind: {mods.size} nearby modules left out: {e}"
  let tNear ← IO.monoMsNow
  let imports := own ++ extra ++ near ++ mathlibImport
  -- options of the package, without linters and without warnings as errors
  let mut opts : Options := {}
  if let some s := setup? then
    for (n, v) in s.options.toOptions do
      let cs := n.components.map (·.toString)
      unless cs.contains "linter" || cs.contains "weak" || n == `warningAsError do
        opts := opts.insert n v
    for d in s.dynlibs do
      Lean.loadDynlib d
  opts := opts.setBool `linter.all false
  let isMod := header.isModule || (setup?.map (·.isModule)).getD false
  let load (imports : Array Import) (st? : Option ModuleSetup) : IO (Environment × String) := do
    try
      -- every import ends with the execution of initializers switched off again
      enableInitializersExecution
      let (env, msgs) ← processHeaderCore header.startPos imports isMod opts {} inputCtx
        (plugins := (st?.map (·.plugins)).getD #[]) (mainModule := mainModule)
        (package? := st?.bind (·.package?)) (arts := (st?.map (·.importArts)).getD {})
      if msgs.hasErrors then
        let first ← match msgs.toList.find? (·.severity == .error) with
          | some m => m.data.toString
          | none => pure "error"
        return (env, firstLine first)
      return (env, "")
    catch e => return (← mkEmptyEnvironment, firstLine (toString e))
  let r ← load imports setup?
  let mut env := r.1
  let mut loadErr := r.2
  if !loadErr.isEmpty && !near.isEmpty then
    notes := notes.push s!"stepfind: {near.size} nearby modules left out, the imports do not load with them: {loadErr}"
    near := #[]
    let r ← load (own ++ extra ++ mathlibImport) setup0?
    env := r.1
    loadErr := r.2
  unless loadErr.isEmpty do
    return (← refuse ("the imports do not load: " ++ loadErr))
  let tImport ← IO.monoMsNow
  let narrow := narrowModules env own
  -- elaborate command by command; remember the environment before each command
  let cmdState0 := Command.mkState env {} opts
  let cmdState0 := { cmdState0 with infoState := { enabled := true } }
  let fctx : Frontend.Context := { inputCtx }
  let fstate : Frontend.State := { commandState := cmdState0, parserState, cmdPos := parserState.pos }
  let loop : Frontend.FrontendM (Array Cand × Nat × Nat × Array String × Array String) := do
    let mut cands : Array Cand := #[]
    let mut traces : Array String := #[]
    let mut ncmd := 0
    let mut nbad := 0
    let mut errs : Array String := #[]
    let mut go := true
    while go do
      Frontend.updateCmdPos
      let cs ← Frontend.getCommandState
      let envB := cs.env
      let scope := cs.scopes.head!
      let pmctx : Parser.ParserModuleContext :=
        { env := cs.env, options := scope.opts, currNamespace := scope.currNamespace, openDecls := scope.openDecls }
      let (cmd, ps, pmsgs) := Parser.parseCommand inputCtx pmctx (← Frontend.getParserState) {}
      Frontend.setParserState ps
      Frontend.elabCommandAtFrontend cmd
      let cs ← Frontend.getCommandState
      let all := pmsgs.toList ++ cs.messages.toList
      let bad := all.filter (·.severity == .error)
      ncmd := ncmd + 1
      if bad.isEmpty then
        let mut found : Array Cand := #[]
        for t in cs.infoState.trees do
          found := collect ncmd envB none t found
          if a.trace then traces := traceTree 0 false t traces
        -- the body of the declaration is a step of its own kind
        let body? := bodyRange? cmd
        let tbl := seqTable cmd [] {}
        found := found.filterMap fun c =>
          if (c.kind == "step" || c.kind == "term") && body? == some (c.a, c.b) then some { c with kind := "decl" }
          else if c.kind == "step" then
            match tbl[(c.a, c.b)]? with
            | some i =>
              let oneLine := (fm.toPosition ⟨c.a⟩).line == (fm.toPosition ⟨c.b⟩).line
              if i.tactics ≤ 1 && oneLine && plainWords.contains i.head then none
              else if i.isHave then some { c with kind := "have" }
              else some c
            | none => some c
          else some c
        cands := cands ++ found
      else
        nbad := nbad + 1
        if errs.size < 3 then
          if let some m := bad.head? then
            let txt ← m.data.toString
            errs := errs.push (s!"{a.file}:{m.pos.line}: " ++ firstLine txt)
      go := !Parser.isTerminalCommand cmd
    return (cands, ncmd, nbad, errs, traces)
  let ((cands, ncmd, nbad, errs, traces), _) ← (loop.run fctx).run fstate
  let tElab ← IO.monoMsNow
  -- which steps are worth a search: size, and one candidate per source range
  let lineOf (p : Nat) : Nat := (fm.toPosition ⟨p⟩).line
  let mut count : Std.HashMap (String × Nat × Nat) Nat := {}
  for c in cands do
    count := count.insert (c.kind, c.a, c.b) (count.getD (c.kind, c.a, c.b) 0 + 1)
  let mut seen : Std.HashSet (Nat × Nat) := {}
  let mut todo : Array Cand := #[]
  let mut nRepeated := 0
  for c in cands do
    let lines := lineOf c.b - lineOf c.a + 1
    let big := match c.kind with
      | "decl" => true
      | "have" => true
      | "tail" => lines ≥ 3
      | _ => lines ≥ 2
    unless big do continue
    if c.kind != "term" && count.getD (c.kind, c.a, c.b) 0 > 1 then
      nRepeated := nRepeated + 1
      continue
    if seen.contains (c.a, c.b) then continue
    seen := seen.insert (c.a, c.b)
    todo := todo.push c
  todo := todo.qsort fun x y =>
    kindRank x.kind < kindRank y.kind || (kindRank x.kind == kindRank y.kind && x.a < y.a)
  -- the index of the library, built once and outside every cap
  let warm : ContextInfo := { env, fileMap := fm, ngen := { namePrefix := `_stepfind } }
  let initErr ← try
      warm.runMetaM {} <| withTheReader Core.Context (fun k => { k with maxHeartbeats := 0 }) do
        let _ ← LibrarySearch.libSearchFindDecls (mkConst ``True)
        pure ""
    catch e => pure (toString e)
  let tInit ← IO.monoMsNow
  let logPath := if a.log.isEmpty then s!"{a.file}.stepfind.log" else a.log
  let mut logLines : Array String := traces
  unless near.isEmpty do
    logLines := logLines.push ("nearby modules: " ++ " ".intercalate (near.toList.map (·.module.toString)))
  let mut results : Array (Cand × Outcome × Nat) := #[]
  let mut late : Array (Cand × Nat) := #[]
  let mut notTried := 0
  let mut nTimeout := 0
  let deadline := t0 + a.budget * 1000
  -- local facts, declarations and bullets first: short cap, then the long cap for those over it;
  -- proof terms and block ends only with what is left of the budget
  let isPrime (c : Cand) : Bool := c.kind == "have" || c.kind == "decl" || c.kind == "step"
  for c in todo.filter isPrime do
    if (← IO.monoMsNow) > deadline then
      notTried := notTried + 1
      continue
    let s ← IO.monoMsNow
    let o ← runCand c 10000 narrow
    let ms := (← IO.monoMsNow) - s
    match o with
    | .timeout => late := late.push (c, ms)
    | _ => results := results.push (c, o, ms)
  for (c, ms1) in late do
    if (← IO.monoMsNow) > deadline then
      nTimeout := nTimeout + 1
      results := results.push (c, .timeout, ms1)
      continue
    let s ← IO.monoMsNow
    let o ← runCand c 60000 narrow
    let ms := (← IO.monoMsNow) - s
    if let .timeout := o then nTimeout := nTimeout + 1
    results := results.push (c, o, ms1 + ms)
  for c in todo.filter (fun c => !isPrime c) do
    if (← IO.monoMsNow) > deadline then
      notTried := notTried + 1
      continue
    let s ← IO.monoMsNow
    let o ← runCand c 10000 narrow
    let ms := (← IO.monoMsNow) - s
    if let .timeout := o then nTimeout := nTimeout + 1
    results := results.push (c, o, ms)
  let tEnd ← IO.monoMsNow
  -- report
  let mut nHit := 0
  let mut nUnprinted := 0
  let mut nTrivial := 0
  let mut nSame := 0
  let mut nSkip := 0
  let mut nData := 0
  let mut hitLines : Array (Nat × String) := #[]
  for (c, o, ms) in results do
    let decl := match c.ctx.parentDecl? with
      | some n => s!" in {privateToUserName n}"
      | none => ""
    let loc := s!"{a.file}:{lineOf c.a}-{lineOf c.b}: {c.kind}{decl}"
    let txt ← match o with
      | .hit lem term origin needs =>
        nHit := nHit + 1
        let imp := if needs.isEmpty then "" else s!"; needs `{needs}`"
        let l := s!"{loc}: closed by `exact {term}`  [{privateToUserName lem}, {origin}{imp}]"
        hitLines := hitLines.push (c.a, l)
        pure s!"HIT {l}"
      | .unprinted lem term =>
        nUnprinted := nUnprinted + 1
        pure s!"UNPRINTED {loc}: lemma {lem} closes it, but the printed term does not elaborate again: {term}"
      | .trivial w => nTrivial := nTrivial + 1; pure s!"trivial {loc}: {w}"
      | .same lem => nSame := nSame + 1; pure s!"same {loc}: {lem} is what the source uses"
      | .nothing => pure s!"none {loc}"
      | .timeout => pure s!"timeout {loc}"
      | .data => nData := nData + 1; pure s!"data {loc}"
      | .skip why => nSkip := nSkip + 1; pure s!"skip {loc}: {why}"
    logLines := logLines.push s!"{txt}  ({ms} ms, at {secs ((← IO.monoMsNow) - t0)} s)"
  for (_, l) in hitLines.qsort (fun x y => x.1 < y.1) do
    IO.println l
  for n in notes do
    IO.println n
  for e in errs do
    IO.println s!"stepfind: error in the file, its command is skipped: {e}"
  unless initErr.isEmpty do
    IO.println ("stepfind: the library index could not be built: " ++ firstLine initErr)
  let space := if wide then "own imports + Mathlib" else "own imports"
  let space := if extra.isEmpty then space else s!"{space} + {extra.size} named"
  let space := if near.isEmpty then space else s!"{space} + {near.size} nearby project modules"
  let kinds := ", ".intercalate (["have", "decl", "step", "term", "tail"].map fun k => s!"{(todo.filter (·.kind == k)).size} {k}")
  let summary := s!"stepfind: {a.file}: {nHit} hit(s); {todo.size - nData} steps of {todo.size} blocks ({kinds}), " ++
    s!"{results.size} tried, {notTried} not tried (budget {a.budget} s), {nTimeout} over the cap, " ++
    s!"{nTrivial} trivial, {nSame} same lemma as the source, {nUnprinted} unprintable, {nSkip} skipped, " ++
    s!"{nRepeated} repeated blocks left out; {ncmd} commands, {nbad} with errors; search in {space}; " ++
    s!"nearby {secs (tNear - t0)} s, import {secs (tImport - tNear)} s, elaboration {secs (tElab - tImport)} s, index {secs (tInit - tElab)} s, " ++
    s!"search {secs (tEnd - tInit)} s, total {secs (tEnd - t0)} s; log {logPath}"
  IO.println summary
  try
    IO.FS.writeFile logPath ("\n".intercalate (logLines.toList ++ [summary]) ++ "\n")
  catch e => IO.println s!"stepfind: the log could not be written: {e}"
  return 0

end StepFind

unsafe def main (args : List String) : IO UInt32 :=
  StepFind.run args
