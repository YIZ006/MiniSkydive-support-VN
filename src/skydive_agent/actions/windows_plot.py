"""Direct polynomial plots on the existing Windows annotation surface."""
import ast
import re

import numpy as np

from ..types import ActionCommand
from .windows_launch import _plain


def polynomial(text):
    text = re.sub("[⁰¹²³⁴⁵⁶⁷⁸⁹]+", lambda m: "^" + m[0].translate(
        str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")), text)
    text = re.sub(r"\s+", "", text).replace("−", "-").replace("×", "*").replace(",", ".")
    text = re.sub(r"^(?:y|f\(x\))=", "", text)
    text = re.sub(r"=0$", "", text)
    if not re.fullmatch(r"[0-9x.+*()^-]{1,180}", text) or "x" not in text:
        raise ValueError
    code = re.sub(r"(?<=[0-9x)])(?=[x(])", "*", text).replace("^", "**")
    def parse(node):
        if isinstance(node, ast.Name) and node.id == "x":
            return np.polynomial.Polynomial([0., 1.])
        if isinstance(node, ast.Constant) and abs(node.value) <= 1e6:
            return np.polynomial.Polynomial([float(node.value)])
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return -parse(node.operand) if isinstance(node.op, ast.USub) else parse(node.operand)
        if not isinstance(node, ast.BinOp):
            raise ValueError
        a = parse(node.left)
        if isinstance(node.op, ast.Pow):
            n = node.right
            if not isinstance(n, ast.Constant) or type(n.value) != int or not 0 <= n.value <= 12:
                raise ValueError
            result = a ** n.value
        elif isinstance(node.op, (ast.Add, ast.Sub, ast.Mult)):
            b = parse(node.right)
            result = a+b if isinstance(node.op, ast.Add) else a-b if isinstance(node.op, ast.Sub) else a*b
        else:
            raise ValueError
        if result.degree() > 12 or not np.all(np.abs(result.coef) <= 1e12):
            raise ValueError
        return result
    return text, parse(ast.parse(code, mode="eval").body)


def request(goal, previous=""):
    text = _plain(goal).strip(" .!?")
    draw = re.search(r"\b(?:ve|phac hoa|plot|graph|draw)\b", text)
    if not draw or (draw[0] == "ve" and re.search(r"\bvề\b", goal.lower()) and "vẽ" not in goal.lower()) or re.search(r"\b(?:khong ve|dung ve|dung co ve|khong can ve|tim kiem|search|google|desmos|geogebra|web|paint|excel)\b", text):
        return None
    before, after = text[:draw.start()], text[draw.end():]
    follow = re.fullmatch(r"(?:(?:thi|ban|hay|mini|truc tiep) )*ve(?: (?:tay|truc tiep|ra|len|tren|man hinh|di|cung duoc|lai|do thi|nay|cho toi|nhe))*", text)
    if follow and previous:
        expr = previous
    elif follow and "do thi" not in text:
        return None
    elif re.search(r"\b(?:do thi|ham so|plot|graph)\b", text) or re.search(r"(?:y\s*=|x[\^²³⁴])",after):
        expr = before if "x" in before else after
        expr = re.sub(r"\b(?:do thi|ham so|ham|cua|cho toi|cho minh|giup toi|giup minh|truc tiep|tren man hinh|di|nhe|nay|hay|ban)\b", " ", expr).strip(" :,")
    else:
        return None
    try:
        formula, poly = polynomial(expr)
    except (ValueError, SyntaxError, OverflowError):
        return ActionCommand(verb="plot", args={"question":"Bạn nhập lại hàm cần vẽ dạng y = ... nhé. Mini hỗ trợ đa thức theo x."}, raw="plot clarify")
    return ActionCommand(verb="plot", args={"formula":formula, "coef":poly.coef.tolist()}, raw="plot "+formula)


def marks(args):
    p = np.polynomial.Polynomial(args["coef"])
    def real(poly):
        return sorted(float(z.real) for z in poly.roots() if abs(z.imag)<1e-7 and abs(z.real)<1000)
    roots = real(p)
    critical = real(p.deriv())
    span = max([2.0]+[abs(x)*1.24 for x in roots+critical])
    xs = np.linspace(-span,span,901)
    ys = p(xs)
    height = max([1.,abs(p(0))*1.4]+[abs(p(x))*1.35 for x in critical]+[float(np.max(np.abs(ys)))*.08])
    def path(points, color, width):
        return dict(shape="path",color=color,params=dict(norm_points=points,width=width))
    def label(x,y,text):
        return dict(shape="label",color="#f8fafc",params=dict(nx=x,ny=y,text=text,size=14))
    yield path([[.16,.52],[.84,.52]],"#65ceff",2)
    yield path([[.5,.16],[.5,.88]],"#65ceff",2)
    yield label(.845,.51,"x")
    yield label(.505,.145,"y")
    pretty = re.sub(r"\^(\d+)", lambda m: m[1].translate(
        str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")), args["formula"])
    yield label(.18,.09,"y = "+pretty.replace("-", " − ").replace("+", " + ").replace("*", "·"))
    yield label(.505,.84,f"−{height:.3g}")
    yield label(.505,.19,f"{height:.3g}")
    yield label(.12,.46,f"−{span:.3g}")
    yield label(.80,.46,f"{span:.3g}")
    points=[]
    for x,y in zip(xs.tolist(),ys.tolist()):
        if abs(y)<=height:
            points.append([.5+.32*x/span,.52-.32*y/height])
        else:
            if len(points)>1:
                yield path(points,"#ff654b",4)
            points=[]
    if len(points)>1:
        yield path(points,"#ff654b",4)
    last=-1
    for x in roots:
        pos=.5+.32*x/span
        if pos-last>.045:
            offset = -.044 if p.deriv()(x) < 0 else .009
            yield label(pos+offset,.54,f"{x:.4g}")
            last=pos
