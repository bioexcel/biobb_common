# type: ignore
from biobb_common.tools import test_fixtures as fx
from biobb_common.configuration.settings import ConfReader, GALAXY_CHARACTER_MAP


class TestConfReader():
    def setup_class(self):
        fx.test_setup(self, 'confreader')

    def teardown_class(self):
        # pass
        fx.test_teardown(self)

    def test_confreader_properties(self):
        print()  # Add a new line for better readability in the console
        for file_name in ['config_complete', 'config_empty', 'config_nostep', 'config_nostep_globals', 'config_nostep_json']:
            conf = ConfReader(self.paths[file_name])
            assert fx.compare_object_pickle(conf.get_prop_dic(), self.paths[f'ref_{file_name}_pkl'], ignore_keys=['path', 'working_dir_path', 'sandbox_path', 'global_properties_list'])

        with fx.raises(Exception):
            conf = ConfReader(self.paths['config_incomplete'])

    def test_confreader_galaxy_json(self):
        # Galaxy passes the JSON of the properties form escaped: { -> __oc__, " -> __dq__, # -> __pd__
        config = '{"properties": {"pdb_code": "1AKI", "filter": ["ATOM"], "title": "#1"}}'
        for code, char in GALAXY_CHARACTER_MAP.items():
            config = config.replace(char, code)
        assert config.startswith('__oc____dq__properties__dq__')
        prop_dic = ConfReader(config).get_prop_dic()
        assert (prop_dic['pdb_code'], prop_dic['filter'], prop_dic['title']) == ('1AKI', ['ATOM'], '#1')

    def test_confreader_paths(self):
        print()  # Add a new line for better readability in the console
        for file_name in ['config_complete', 'config_empty', 'config_nostep', 'config_nostep_globals']:
            conf = ConfReader(self.paths[file_name])
            assert fx.compare_object_pickle(conf.get_paths_dic(), self.paths[f'ref_{file_name}_paths_pkl'], ignore_keys=['working_dir_path', 'sandbox_path', 'global_properties_list'], ignore_substring='/Users/pau/projects/biobb_common/')
