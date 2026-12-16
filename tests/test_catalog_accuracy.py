import unittest
from l4visual.catalog import Catalog
from l4visual.official_docs import official_functions
from l4visual.models import default_project
from l4visual.ai_tools import ToolSession
from l4visual.api_docs import method_tooltip


class CatalogAccuracy(unittest.TestCase):
    def setUp(self):
        self.c = Catalog()
        self.addCleanup(self.c.close)
        p = default_project()
        self.tools = ToolSession(p,p.documents[0].id)
        self.addCleanup(self.tools.close)

    def search(self, query, category='all'):
        return self.tools.execute('search_catalog',dict(query=query,category=category))['results']

    def test_defaults_and_aliases(self):
        for doc in official_functions().values():
            for p in doc['parameters']:
                self.assertNotIn('=',p['type'])
                self.assertNotIn('=',p['name'])
                self.assertNotEqual(p['name'],'null')
        rows = self.search('IncludeScript','api')
        self.assertEqual(sum(r['name']=='IncludeScript' for r in rows),1)
        self.assertEqual(rows[0]['parameters'][1]['default'],'null')
        self.assertIn('scope = null',method_tooltip(self.c.method('Global','IncludeScript')))
        self.assertEqual(self.search('Vector.Cross')[0]['returns'],'Vector')
        self.assertEqual(self.search('Entities.FindByName')[0]['receiver'],'Entities')

    def test_all_records_have_provenance(self):
        from l4visual.catalog_info import method_info, event_info, prop_info
        from l4visual.netprop_catalog import load_netprops
        for row in self.c.methods():
            info = method_info(row)
            self.assertTrue(info['source'] and info['description'] and info['evidence'])
        for row in self.c.events():
            info = event_info(row)
            self.assertTrue(info['description'] and info['evidence'])
            for field in info['fields']:
                self.assertTrue(field['evidence'])
        for cls,data in load_netprops().items():
            for prop in data['props']:
                info = prop_info(cls,prop)
                self.assertTrue(info['description'] and info['document_path'])
        self.assertEqual(self.search('player_spawn','event')[0]['evidence'],'legacy')
        self.assertEqual(self.search('vote_started','event')[0]['fields'][0]['evidence'],'undocumented')

    def test_class_and_property_path(self):
        row = self.search('CTerrorPlayer.m_iHealth','netprop')[0]
        self.assertEqual(row['table'],'CTerrorPlayer')
        self.assertEqual(row['declaring_class'],'CBasePlayer')
        self.assertEqual(row['type'],'integer')
        self.assertFalse(self.search('CBaseEntity.missingField','netprop'))
        self.assertEqual(self.search('m_flPoseParameter','netprop')[0]['length'],24)
        self.assertIn('TraceLine',self.search('trace_ray','utility')[0]['description'])
        self.assertFalse(self.search('NoSuchOwner.GetOrigin','api'))

    def test_sidebar_and_ai_agree_and_do_not_expose_delivery_flags(self):
        from l4visual.catalog_info import method_rows
        from l4visual.event_metadata import EVENT_FIELDS
        rows = list(method_rows(self.c))
        self.assertEqual(len(rows),632)
        self.assertEqual(next(r for r in rows if r['name']=='Cross' and r['owner']=='Vector')['returns'],'Vector')
        self.assertEqual(list(method_rows(self.c,'NetProps.GetPropInt'))[0]['owner'],'CNetPropManager')
        self.assertEqual(len([r for r in rows if r['name']=='IncludeScript']),1)
        for event in ('vote_started','vote_passed','vote_failed'):
            self.assertNotIn('reliable',EVENT_FIELDS[event])
            self.assertNotIn('reliable',[p['name'] for p in self.search(event,'event')[0]['fields']])
