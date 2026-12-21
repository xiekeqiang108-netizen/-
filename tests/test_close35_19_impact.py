import pytest
from app.project_impact import analyze_impact
from app.project_graph import summarize


def test_transitive_cycle_and_tests():
    graph = {'a.py': {'b.py'}, 'b.py': {'a.py'}, 'tests/test_a.py': {'a.py'}, 'unrelated.py': set()}
    result = analyze_impact(summarize(graph, dict.fromkeys(graph, 'imports')), ['b.py'])
    assert result['affected'] == [{'path':'a.py','distance':1}, {'path':'tests/test_a.py','distance':2}]
    assert result['test_candidates'] == ['tests/test_a.py']
    assert result['requires_full_regression'] and not result['execution_allowed']


def test_unknown_and_partial():
    result = analyze_impact(summarize({'a.py':set()}, {}), ['missing.py'])
    assert result['unknown'] == ['missing.py'] and result['index_partial']
    assert result['affected'] == []


@pytest.mark.parametrize('edge', [['a','missing'], ['a'], 'aa', [[], 'a']])
def test_invalid_edge(edge):
    with pytest.raises(ValueError):
        analyze_impact({'schema':1,'nodes':['a'],'edges':[edge]}, ['a'])


def test_networkx_reference():
    nx = pytest.importorskip('networkx')
    import random
    rng = random.Random(19)
    for _ in range(100):
        graph = {str(i):set() for i in range(20)}
        for a in graph:
            graph[a] = {b for b in graph if a != b and rng.random() < .08}
        g = nx.DiGraph(graph)
        result = analyze_impact(summarize(graph, {}), ['0'])
        assert {x['path']:x['distance'] for x in result['affected']} == {n:d for n,d in nx.single_source_shortest_path_length(g.reverse(), '0').items() if n != '0'}
