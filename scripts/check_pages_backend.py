"""Block deployment of the unified UI to the retired API or legacy demo D1."""
import copy,pathlib,sys,tomllib,unittest

ROOT=pathlib.Path(__file__).resolve().parents[1]
TARGET='5bmath-api-release-20261129'

def validate(config):
    if config.get('name')!='5bmath':raise ValueError('Wrong Pages project')
    if config.get('pages_build_output_dir')!='./work/pages-release':raise ValueError('Unexpected build output')
    production={**config,**config.get('env',{}).get('production',{})}
    bindings=production.get('services',[])
    if len(bindings)!=1 or bindings[0].get('binding')!='BACKEND' or bindings[0].get('service')!=TARGET:
        raise ValueError('Unified Pages must use the current B API, never the retired A API')
    if production.get('d1_databases'):raise ValueError('Production must not expose the legacy demo D1')
    return True

class DeploymentRegression(unittest.TestCase):
    def setUp(self):
        self.good={'name':'5bmath','pages_build_output_dir':'./work/pages-release','services':[{'binding':'BACKEND','service':TARGET}]}
    def test_retired_root_backend_is_blocked(self):
        bad=copy.deepcopy(self.good);bad['services'][0]['service']='5bmath-api'
        with self.assertRaises(ValueError):validate(bad)
    def test_retired_production_override_is_blocked(self):
        bad=copy.deepcopy(self.good);bad['env']={'production':{'services':[{'binding':'BACKEND','service':'5bmath-api'}]}}
        with self.assertRaises(ValueError):validate(bad)
    def test_legacy_d1_cannot_be_reintroduced(self):
        bad=copy.deepcopy(self.good);bad['d1_databases']=[{'binding':'DB','database_id':'fake'}]
        with self.assertRaises(ValueError):validate(bad)
    def test_preview_is_separate_from_production(self):
        good=copy.deepcopy(self.good);good['env']={'preview':{'services':[{'binding':'BACKEND','service':'5bmath-api-preview'}],'d1_databases':[{'binding':'DB','database_id':'fake'}]}}
        self.assertTrue(validate(good))

if __name__=='__main__':
    validate(tomllib.loads((ROOT/'wrangler.toml').read_text(encoding='utf8')))
    if '--self-test'in sys.argv:
        result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(DeploymentRegression))
        if not result.wasSuccessful():raise SystemExit(1)
    print('Pages production: current B backend; no legacy D1; configuration guard passed.')
