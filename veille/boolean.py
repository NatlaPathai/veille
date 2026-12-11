"""Small explicit boolean grammar; never evaluates user code or SQL."""
import re
import unicodedata


def normalize(text):
    return ''.join(c for c in unicodedata.normalize('NFKD', text.casefold()) if not unicodedata.combining(c))


class EquationError(ValueError):
    pass


def parse(expression):
    if len(expression) > 4000:
        raise EquationError('Équation trop longue (4 000 caractères maximum).')
    tokens = re.findall(r'"[^"\n]*"|\(|\)|[^\s()]+', expression)
    if len(tokens) > 300:
        raise EquationError('Équation trop complexe (300 éléments maximum).')
    if not tokens:
        return ('all',)
    index = 0

    def atom():
        nonlocal index
        if index >= len(tokens):
            raise EquationError('Un mot ou une parenthèse est attendu.')
        token = tokens[index]
        index += 1
        if token.upper() == 'NOT':
            return ('not', atom())
        if token == '(':
            node = disjunction()
            if index >= len(tokens) or tokens[index] != ')':
                raise EquationError('Parenthèse fermante manquante.')
            index += 1
            return node
        if token in [')'] or token.upper() in ['AND', 'OR']:
            raise EquationError(f'Élément inattendu : {token}.')
        if '"' in token and not (token.startswith('"') and token.endswith('"') and len(token) > 2):
            raise EquationError('Expression entre guillemets incomplète ou vide.')
        word = normalize(token.strip('"'))
        if '*' in word[:-1] or word == '*':
            raise EquationError('La troncature * doit terminer un mot, par exemple pédagog*.')
        return ('word', word)

    def conjunction():
        nonlocal index
        node = atom()
        while index < len(tokens) and tokens[index].upper() == 'AND':
            index += 1
            node = ('and', node, atom())
        return node

    def disjunction():
        nonlocal index
        node = conjunction()
        while index < len(tokens) and tokens[index].upper() == 'OR':
            index += 1
            node = ('or', node, conjunction())
        return node

    try:
        tree = disjunction()
    except RecursionError:
        raise EquationError('Imbrication excessive.')
    if index != len(tokens):
        raise EquationError(f'Opérateur AND ou OR attendu avant « {tokens[index]} ».')
    return tree


def matches(expression, text):
    tree = parse(expression)
    text = normalize(text)

    def visit(node):
        op = node[0]
        if op == 'all': return True
        if op == 'not': return not visit(node[1])
        if op == 'and': return visit(node[1]) and visit(node[2])
        if op == 'or': return visit(node[1]) or visit(node[2])
        term = node[1]
        pattern = re.escape(term.rstrip('*'))
        pattern = pattern.replace(r'\ ', r'\s+')
        return re.search(r'(?<!\w)' + pattern + (r'\w*' if term.endswith('*') else r'(?!\w)'), text) is not None
    return visit(tree)
