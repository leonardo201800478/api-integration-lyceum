"""
qstione/config/filtros.py
Configuração centralizada de filtros para importações do Qstione.
Ajuste estas constantes a cada novo período letivo.
"""

# =============================================================================
# CONSTANTES DE FILTRO – CENTRALIZADAS PARA MANUTENÇÃO
# =============================================================================

# ANO e PERÍODO (semestre) vigentes para as cargas
ANO_VIGENTE = 2027
PERIODOS_VIGENTES = ['1']          # semestres letivos
SEMESTRE_OFERTA_FIXO = '2027.1'                # formato AAAAS

# Faculdades / Unidades organizacionais incluídas
FACULDADES_INCLUIDAS = ['001', '007']   # Nível de Curso

# Áreas de conhecimento que devem ser importadas
# Inclui: Obrigatória, Optativa, Disciplinas Obrigatórias, Extensão Curricularizada, NULL e vazio
AREAS_CONHECIMENTO_INCLUIDAS = [
    'Obrigatória',
    'Optativa',
    'Disciplinas Obrigatórias',
    'Extensão Curricularizada',
    'Pesquisa Curricularizada',
    None,        # valor nulo
    ''           # string vazia
]

# Status de turma considerado
SITUACAO_TURMA_VALIDA = 'aberta'