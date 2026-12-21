from scripts.accept20 import probe


def test_probe_requires_cleanup_and_observed_output(tmp_path):
    def fake(command, root, env, stream, seconds, **kw):
        assert root == tmp_path and kw['output_limit'] == 4096
        if '8192' in command[-1]:
            stream.write(b'x'*8192)
            return 'output_limit', None, True, False
        stream.write(b'ready')
        if seconds == 3:
            return 'timeout', None, True, True
        return 'passed', 0, True, False
    assert probe(fake, tmp_path)['passed']
    for clean in (True,False):
        result = probe(lambda *a,**kw: ('passed',0,clean,False), tmp_path)
        assert not result['passed']
        if not clean:
            assert len(result['checks']) == 1
