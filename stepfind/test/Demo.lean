module

/-! Self test of stepfind: steps that a lemma of the core library closes, and steps that must not be reported. -/

theorem demo_le (a b c : Nat) (h : a ≤ b) : a + c ≤ b + c := by
  induction c with
  | zero => exact h
  | succ n ih => exact Nat.succ_le_succ ih

theorem demo_have (a b c : Nat) (h : a ≤ b) (ha : 0 < a) : a + c ≤ b + c ∧ 0 < a := by
  have h2 : a + c ≤ b + c := by
    induction c with
    | zero => exact h
    | succ n ih => exact Nat.succ_le_succ ih
  exact ⟨h2, ha⟩

theorem demo_term (a b c : Nat) (h₁ : a ≤ b) (h₂ : b ≤ c) : a ≤ c :=
  Nat.le_trans
    h₁ h₂

theorem demo_same (a b : Nat) : a + b = b + a := by
  rw [Nat.add_comm]

theorem demo_open (a b : Nat) (h : a = b) : b * b + a = a * a + b := by
  subst h
  rfl

theorem demo_short (a b : Nat) (h : a ≤ b) (f : Nat → Nat) (hf : ∀ x y, x ≤ y → f x ≤ f y) : f (a + 1) ≤ f (b + 1) := by
  have h1 : a + 1 ≤ b + 1 := by
    by_cases hab : a = b <;> omega
  have h3 : 0 ≤ a := by omega
  exact hf _ _ h1

theorem demo_compute : (2 : Nat) + 2 = 4 := by
  decide
