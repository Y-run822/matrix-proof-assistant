import Mathlib.Data.Matrix.Mul

set_option warningAsError true

universe u

theorem transposeProduct {R : Type u} [CommSemiring R] {m n p : Nat}
    (A : Matrix (Fin m) (Fin n) R) (B : Matrix (Fin n) (Fin p) R) :
    (A * B).transpose = B.transpose * A.transpose := by
  exact Matrix.transpose_mul A B

#print axioms transposeProduct
