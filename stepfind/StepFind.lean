/-
stepfind: which proof steps of a Lean file does ONE existing library lemma already close?

  lake env lean --run StepFind.lean <File.lean> [--budget <seconds>] [--narrow] [--also <Mod,Mod,..>] [--log <path>]

The file is elaborated once, with its own imports plus `import Mathlib` (unless `--narrow`, or Mathlib's
built files are not there) plus the modules of `--also`. For every proof block that closes one goal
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

unsafe def run (args : List String) : IO UInt32 := do
  let t0 ← IO.monoMsNow
  let a ← match parseArgs {} args with
    | .ok a => pure a
    | .error e => return (← refuse s!"{e}; usage: lean --run StepFind.lean <File.lean> [--budget <seconds>] [--narrow] [--also <Mod,..>] [--log <path>]")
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
  let mut setup? : Option ModuleSetup := none
  if (← System.FilePath.pathExists "lakefile.toml") || (← System.FilePath.pathExists "lakefile.lean") then
    let hdr : ModuleHeader := { imports := own ++ extra, isModule := header.isModule }
    let largs := if extra.isEmpty then #["setup-file", a.file] else #["setup-file", a.file, (toJson hdr).compress]
    let out ← try IO.Process.output { cmd := "lake", args := largs }
      catch e => return (← refuse s!"lake setup-file could not start: {e}")
    if out.exitCode != 0 then
      let tail := " | ".intercalate (((out.stderr.splitOn "\n").filter (· ≠ "")).reverse.take 6).reverse
      return (← refuse s!"lake setup-file failed (exit {out.exitCode}): {tail}")
    let some js := ((out.stdout.splitOn "\n").filter (·.startsWith "{")).getLast?
      | return (← refuse "lake setup-file printed no setup")
    match Json.parse js >>= fromJson? (α := ModuleSetup) with
    | .ok s => setup? := some s
    | .error e => return (← refuse s!"the setup of lake setup-file is unreadable: {e}")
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
  let imports := own ++ extra ++ (if wide then #[({ module := `Mathlib, isExported := false } : Import)] else #[])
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
  let (env, msgs) ← processHeaderCore header.startPos imports
    (header.isModule || (setup?.map (·.isModule)).getD false) opts {} inputCtx
    (plugins := (setup?.map (·.plugins)).getD #[]) (mainModule := mainModule)
    (package? := setup?.bind (·.package?)) (arts := (setup?.map (·.importArts)).getD {})
  if msgs.hasErrors then
    let first ← match msgs.toList.find? (·.severity == .error) with
      | some m => m.data.toString
      | none => pure ""
    return (← refuse ("the imports do not load: " ++ firstLine first))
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
  let mut results : Array (Cand × Outcome × Nat) := #[]
  let mut late : Array Cand := #[]
  let mut notTried := 0
  let deadline := t0 + a.budget * 1000
  for c in todo do
    if (← IO.monoMsNow) > deadline then
      notTried := notTried + 1
      continue
    let s ← IO.monoMsNow
    let o ← runCand c 10000 narrow
    let ms := (← IO.monoMsNow) - s
    match o with
    | .timeout => late := late.push c
    | _ => results := results.push (c, o, ms)
  let mut nTimeout := 0
  for c in late do
    if (← IO.monoMsNow) > deadline then
      nTimeout := nTimeout + 1
      results := results.push (c, .timeout, 0)
      continue
    let s ← IO.monoMsNow
    let o ← runCand c 100000 narrow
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
  for e in errs do
    IO.println s!"stepfind: error in the file, its command is skipped: {e}"
  unless initErr.isEmpty do
    IO.println ("stepfind: the library index could not be built: " ++ firstLine initErr)
  let space := if wide then "own imports + Mathlib" else "own imports"
  let space := if extra.isEmpty then space else s!"{space} + {extra.size} more"
  let kinds := ", ".intercalate (["have", "decl", "step", "term", "tail"].map fun k => s!"{(todo.filter (·.kind == k)).size} {k}")
  let summary := s!"stepfind: {a.file}: {nHit} hit(s); {todo.size - nData} steps of {todo.size} blocks ({kinds}), " ++
    s!"{results.size} tried, {notTried} not tried (budget {a.budget} s), {nTimeout} over the cap, " ++
    s!"{nTrivial} trivial, {nSame} same lemma as the source, {nUnprinted} unprintable, {nSkip} skipped, " ++
    s!"{nRepeated} repeated blocks left out; {ncmd} commands, {nbad} with errors; search in {space}; " ++
    s!"import {secs (tImport - t0)} s, elaboration {secs (tElab - tImport)} s, index {secs (tInit - tElab)} s, " ++
    s!"search {secs (tEnd - tInit)} s, total {secs (tEnd - t0)} s; log {logPath}"
  IO.println summary
  try
    IO.FS.writeFile logPath ("\n".intercalate (logLines.toList ++ [summary]) ++ "\n")
  catch e => IO.println s!"stepfind: the log could not be written: {e}"
  return 0

end StepFind

unsafe def main (args : List String) : IO UInt32 :=
  StepFind.run args
