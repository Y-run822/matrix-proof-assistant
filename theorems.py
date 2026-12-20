"""Matrix theorem specifications supported by the cached mathlib import."""

from dataclasses import dataclass


DEFAULT_THEOREM_ID = "transpose_mul"
MATRIX_IMPORT = "import Mathlib.Data.Matrix.Mul"


@dataclass(frozen=True)
class TheoremSpec:
    id: str
    name: str
    short_label: str
    lean_name: str
    output_filename: str
    import_stmt: str
    statement: str
    formula_html: str
    formula_aria: str
    dimensions_html: list[str]
    lemma_names: tuple[str, ...]
    arg_orders: tuple[str, ...]
    expected_lemma: str
    expected_order: str
    fault_lemma: str
    fault_order: str
    repair_hint: str
    math_markdown: str
    fault_explanation: str


def dimension(matrix: str, rows: str, cols: str) -> str:
    return f"<span><var>{matrix}</var> ∈ <var>R</var><sup>{rows}×{cols}</sup></span>"


THEOREMS = {
    spec.id: spec for spec in (
        TheoremSpec(
            id="transpose_mul",
            name="矩阵乘积的转置公式",
            short_label="乘积转置",
            lean_name="transposeProduct",
            output_filename="TransposeProduct.lean",
            import_stmt=MATRIX_IMPORT,
            statement="""theorem transposeProduct {R : Type u} [CommSemiring R] {m n p : Nat}
    (A : Matrix (Fin m) (Fin n) R) (B : Matrix (Fin n) (Fin p) R) :
    (A * B).transpose = B.transpose * A.transpose""",
            formula_html="(<var>A</var> · <var>B</var>)<sup>T</sup> = <var>B</var><sup>T</sup> · <var>A</var><sup>T</sup>",
            formula_aria="A与B乘积的转置等于B的转置乘以A的转置",
            dimensions_html=[dimension("A", "m", "n"), dimension("B", "n", "p")],
            lemma_names=("Matrix.transpose_mul", "Matrix.mul_apply"),
            arg_orders=("A B", "B A"),
            expected_lemma="Matrix.transpose_mul",
            expected_order="A B",
            fault_lemma="Matrix.transpose_mul",
            fault_order="B A",
            repair_hint="Match (A * B).transpose on the left. The lemma itself reverses the factors on the right.",
            math_markdown=r"""设\(A\)为\(m\times n\)矩阵，\(B\)为\(n\times p\)矩阵，元素属于交换半环。两边都有\(p\)行、\(m\)列。固定行\(i\)和列\(j\)，按转置定义交换下标，展开矩阵乘法，再用标量乘法的交换律逐项换序。

\[
((AB)^{\mathsf T})_{ij} = (AB)_{ji}
= \sum_{k=1}^n A_{jk} B_{ki}
= \sum_{k=1}^n B_{ki} A_{jk}
= (B^{\mathsf T} A^{\mathsf T})_{ij}.
\]

对每个\((i,j)\)均成立，所以\((AB)^{\mathsf T}=B^{\mathsf T}A^{\mathsf T}\)。""",
            fault_explanation="演示模式调换了乘积引理的两个实参。Lean尝试匹配BA，但B的列数p与A的行数m相互独立，导致类型不匹配。",
        ),
        TheoremSpec(
            id="transpose_add",
            name="矩阵加法的转置公式",
            short_label="加法转置",
            lean_name="transposeAdd",
            output_filename="TransposeAdd.lean",
            import_stmt=MATRIX_IMPORT,
            statement="""theorem transposeAdd {R : Type u} [Add R] {m n : Nat}
    (A B : Matrix (Fin m) (Fin n) R) :
    (A + B).transpose = A.transpose + B.transpose""",
            formula_html="(<var>A</var> + <var>B</var>)<sup>T</sup> = <var>A</var><sup>T</sup> + <var>B</var><sup>T</sup>",
            formula_aria="A与B之和的转置等于A的转置加B的转置",
            dimensions_html=[dimension("A", "m", "n"), dimension("B", "m", "n")],
            lemma_names=("Matrix.transpose_add", "Matrix.add_apply"),
            arg_orders=("A B",),
            expected_lemma="Matrix.transpose_add",
            expected_order="A B",
            fault_lemma="Matrix.add_apply",
            fault_order="A B",
            repair_hint="The goal is an equality of whole transposed matrices. Match the lemma about transpose of a sum.",
            math_markdown=r"""设\(A,B\)都是\(m\times n\)矩阵，系数类型带加法。两边都有\(n\)行、\(m\)列。固定行\(i\)和列\(j\)，按转置定义交换下标，再按矩阵加法定义逐项相加。

\[
((A+B)^{\mathsf T})_{ij}=(A+B)_{ji}
=A_{ji}+B_{ji}
=(A^{\mathsf T})_{ij}+(B^{\mathsf T})_{ij}
=(A^{\mathsf T}+B^{\mathsf T})_{ij}.
\]

对每个\((i,j)\)均成立，所以两边的矩阵相等。""",
            fault_explanation="演示模式改用逐元素加法引理。该引理还需行列下标，结论是单个元素的等式，与目标的矩阵等式类型不匹配。",
        ),
        TheoremSpec(
            id="transpose_transpose",
            name="矩阵二次转置对合律",
            short_label="二次转置",
            lean_name="transposeTranspose",
            output_filename="TransposeTranspose.lean",
            import_stmt=MATRIX_IMPORT,
            statement="""theorem transposeTranspose {R : Type u} {m n : Nat}
    (A : Matrix (Fin m) (Fin n) R) :
    A.transpose.transpose = A""",
            formula_html="(<var>A</var><sup>T</sup>)<sup>T</sup> = <var>A</var>",
            formula_aria="A转置两次等于A",
            dimensions_html=[dimension("A", "m", "n")],
            lemma_names=("Matrix.transpose_transpose", "Matrix.transpose_apply"),
            arg_orders=("A",),
            expected_lemma="Matrix.transpose_transpose",
            expected_order="A",
            fault_lemma="Matrix.transpose_apply",
            fault_order="A",
            repair_hint="Match the lemma whose left side transposes the entire matrix twice.",
            math_markdown=r"""设\(A\)为\(m\times n\)矩阵。第一次转置把维度变为\(n\times m\)，第二次恢复为\(m\times n\)。固定行\(i\)和列\(j\)，每用一次转置定义就交换一次下标。

\[
((A^{\mathsf T})^{\mathsf T})_{ij}=(A^{\mathsf T})_{ji}=A_{ij}.
\]

对每个\((i,j)\)均成立，所以二次转置恢复原矩阵。""",
            fault_explanation="演示模式改用逐元素转置引理。该引理还需行列下标，只描述一次转置后的单个元素，所得类型与目标不匹配。",
        ),
        TheoremSpec(
            id="mul_assoc",
            name="矩阵乘法结合律",
            short_label="乘法结合律",
            lean_name="matrixMulAssoc",
            output_filename="MatrixMulAssoc.lean",
            import_stmt=MATRIX_IMPORT,
            statement="""theorem matrixMulAssoc {R : Type u} [NonUnitalSemiring R] {m n p q : Nat}
    (A : Matrix (Fin m) (Fin n) R) (B : Matrix (Fin n) (Fin p) R)
    (C : Matrix (Fin p) (Fin q) R) :
    (A * B) * C = A * (B * C)""",
            formula_html="(<var>A</var> · <var>B</var>) · <var>C</var> = <var>A</var> · (<var>B</var> · <var>C</var>)",
            formula_aria="A与B相乘后乘以C等于A乘以B与C的乘积",
            dimensions_html=[dimension("A", "m", "n"), dimension("B", "n", "p"), dimension("C", "p", "q")],
            lemma_names=("Matrix.mul_assoc", "Matrix.mul_add"),
            arg_orders=("A B C", "A C B"),
            expected_lemma="Matrix.mul_assoc",
            expected_order="A B C",
            fault_lemma="Matrix.mul_assoc",
            fault_order="A C B",
            repair_hint="Follow the dimension chain m → n → p → q and match the lemma for regrouping products.",
            math_markdown=r"""设\(A,B,C\)的维度分别为\(m\times n,n\times p,p\times q\)，系数属于无幺半环。固定结果矩阵的行\(i\)和列\(j\)。展开左边，用标量右分配律把乘法移入内层求和。

\[
((AB)C)_{ij}=\sum_{\ell=1}^p (AB)_{i\ell}C_{\ell j}
=\sum_{\ell=1}^p\sum_{k=1}^n (A_{ik}B_{k\ell})C_{\ell j}.
\]

用标量乘法结合律调整括号。加法交换且求和有限，故可交换求和顺序。用标量左分配律提取\(A_{ik}\)，识别内层求和为\(BC\)的对应元素。

\[
\sum_{k=1}^n\sum_{\ell=1}^p A_{ik}(B_{k\ell}C_{\ell j})
=\sum_{k=1}^n A_{ik}(BC)_{kj}
=(A(BC))_{ij}.
\]

对每个\((i,j)\)均成立，所以矩阵乘法满足结合律。""",
            fault_explanation="演示模式把C放在B之前。此时A的列数n须等于C的行数p，但二者相互独立，导致类型不匹配。",
        ),
        TheoremSpec(
            id="mul_add",
            name="矩阵乘法左分配律",
            short_label="左分配律",
            lean_name="matrixMulAdd",
            output_filename="MatrixMulAdd.lean",
            import_stmt=MATRIX_IMPORT,
            statement="""theorem matrixMulAdd {R : Type u} [NonUnitalNonAssocSemiring R] {m n p : Nat}
    (A : Matrix (Fin m) (Fin n) R) (B C : Matrix (Fin n) (Fin p) R) :
    A * (B + C) = A * B + A * C""",
            formula_html="<var>A</var> · (<var>B</var> + <var>C</var>) = <var>A</var> · <var>B</var> + <var>A</var> · <var>C</var>",
            formula_aria="A乘以B与C之和等于A乘以B加A乘以C",
            dimensions_html=[dimension("A", "m", "n"), dimension("B", "n", "p"), dimension("C", "n", "p")],
            lemma_names=("Matrix.mul_add", "Matrix.add_mul"),
            arg_orders=("A B C", "B A C"),
            expected_lemma="Matrix.mul_add",
            expected_order="A B C",
            fault_lemma="Matrix.mul_add",
            fault_order="B A C",
            repair_hint="The sum is the right factor. Pass the left factor first, then the two matrices with matching shapes.",
            math_markdown=r"""设\(A\)为\(m\times n\)矩阵，\(B,C\)为\(n\times p\)矩阵，系数属于无幺非结合半环。固定结果矩阵的行\(i\)和列\(j\)，展开乘法和矩阵加法，再逐项使用标量左分配律。

\[
(A(B+C))_{ij}=\sum_{k=1}^n A_{ik}(B_{kj}+C_{kj})
=\sum_{k=1}^n (A_{ik}B_{kj}+A_{ik}C_{kj}).
\]

用加法的交换律和结合律将有限求和拆成两份，分别识别为\(AB\)和\(AC\)的对应元素。

\[
\sum_{k=1}^n A_{ik}B_{kj}+\sum_{k=1}^n A_{ik}C_{kj}
=(AB)_{ij}+(AC)_{ij}=(AB+AC)_{ij}.
\]

对每个\((i,j)\)均成立，所以矩阵乘法满足左分配律。""",
            fault_explanation="演示模式把B放在左因子的位置，并把A、C当作加数。B的列数p与A的行数m相互独立，导致类型不匹配。",
        ),
        TheoremSpec(
            id="add_mul",
            name="矩阵乘法右分配律",
            short_label="右分配律",
            lean_name="matrixAddMul",
            output_filename="MatrixAddMul.lean",
            import_stmt=MATRIX_IMPORT,
            statement="""theorem matrixAddMul {R : Type u} [NonUnitalNonAssocSemiring R] {m n p : Nat}
    (A B : Matrix (Fin m) (Fin n) R) (C : Matrix (Fin n) (Fin p) R) :
    (A + B) * C = A * C + B * C""",
            formula_html="(<var>A</var> + <var>B</var>) · <var>C</var> = <var>A</var> · <var>C</var> + <var>B</var> · <var>C</var>",
            formula_aria="A与B之和乘以C等于A乘以C加B乘以C",
            dimensions_html=[dimension("A", "m", "n"), dimension("B", "m", "n"), dimension("C", "n", "p")],
            lemma_names=("Matrix.add_mul", "Matrix.mul_add"),
            arg_orders=("A B C", "A C B"),
            expected_lemma="Matrix.add_mul",
            expected_order="A B C",
            fault_lemma="Matrix.add_mul",
            fault_order="A C B",
            repair_hint="The sum is the left factor. Pass the two equal-shaped addends first and the right factor last.",
            math_markdown=r"""设\(A,B\)为\(m\times n\)矩阵，\(C\)为\(n\times p\)矩阵，系数属于无幺非结合半环。固定结果矩阵的行\(i\)和列\(j\)，展开乘法和矩阵加法，再逐项使用标量右分配律。

\[
((A+B)C)_{ij}=\sum_{k=1}^n (A_{ik}+B_{ik})C_{kj}
=\sum_{k=1}^n (A_{ik}C_{kj}+B_{ik}C_{kj}).
\]

用加法的交换律和结合律将有限求和拆成两份，分别识别为\(AC\)和\(BC\)的对应元素。

\[
\sum_{k=1}^n A_{ik}C_{kj}+\sum_{k=1}^n B_{ik}C_{kj}
=(AC)_{ij}+(BC)_{ij}=(AC+BC)_{ij}.
\]

对每个\((i,j)\)均成立，所以矩阵乘法满足右分配律。""",
            fault_explanation="演示模式把C放在第二个加数的位置。A与C的形状分别为m×n和n×p，独立的维度导致类型不匹配。",
        ),
    )
}


def get_theorem(theorem_id: str = DEFAULT_THEOREM_ID) -> TheoremSpec:
    if not isinstance(theorem_id, str) or theorem_id not in THEOREMS:
        raise ValueError("未知的定理编号。")
    return THEOREMS[theorem_id]
