import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'scripts'))  # runtime/ importable under unittest and pytest
import base64,unittest
from runtime.sql_definition import read_sql_project,physical_table

class SQLDefinition(unittest.TestCase):
    def test_primary_key_is_not_always_identity(self):
        sql="""CREATE TABLE [dbo].[Product] (
    [ProductID] INT NOT NULL,
    [Code] NVARCHAR(20) NOT NULL,
    [Price] DECIMAL(19,4) NOT NULL,
    CONSTRAINT [PK] PRIMARY KEY CLUSTERED ([ProductID] ASC),
    CONSTRAINT [UQ] UNIQUE NONCLUSTERED ([Code] ASC)
);"""
        cols={c['name']:c['dbMeta'] for c in physical_table(sql,'dbo','Product')['columns']}
        self.assertTrue(cols['ProductID']['isPrimaryKey'])
        self.assertFalse(cols['ProductID']['isIdentity'])
        self.assertTrue(cols['Code']['isUnique'])
        self.assertEqual(cols['Code']['maxLength'],40)
        self.assertEqual(cols['Price']['numericScale'],4)
        identity=sql.replace('[ProductID] INT NOT NULL','[ProductID] INT IDENTITY (1, 1) NOT NULL')
        self.assertTrue(physical_table(identity,'dbo','Product')['columns'][0]['dbMeta']['isIdentity'])

    def test_unknown_column_definition_fails(self):
        sql="""CREATE TABLE [dbo].[T] (
    [ID] XML NOT NULL,
    CONSTRAINT [PK] PRIMARY KEY CLUSTERED ([ID] ASC)
);"""
        with self.assertRaises(ValueError):physical_table(sql,'dbo','T')
        with self.assertRaises(ValueError):physical_table(sql.replace('XML','INT DEFAULT 1'),'dbo','T')

    def test_definition_endpoint_and_unsafe_part(self):
        class Fake:
            def request(self,*args,**kwargs):self.args=args;return {}
            def finish(self,*args):
                return {'body':{'definition':{'parts':[{'path':self.path,'payloadType':'InlineBase64','payload':base64.b64encode(b'schema').decode()}]}}}
        client=Fake();client.path='dbo/Tables/T.sql'
        _,parts=read_sql_project(client,'workspace','database','schema')
        self.assertEqual(parts[client.path],'schema')
        self.assertEqual(client.args[1],'/workspaces/workspace/sqlDatabases/database/getDefinition?format=sqlproj')
        for path in ['../unsafe','C:/unsafe','/unsafe']:
            client.path=path
            with self.assertRaises(ValueError):read_sql_project(client,'workspace','database','schema')

    def test_command_reads_the_project_and_parses_one_table(self):
        import contextlib,io,json,tempfile
        from pathlib import Path
        from unittest.mock import patch
        import plan
        project={'dbo/Tables/Product.sql':"""CREATE TABLE [dbo].[Product] (
    [ProductID] INT NOT NULL,
    [Code] NVARCHAR(20) NOT NULL,
    CONSTRAINT [PK] PRIMARY KEY CLUSTERED ([ProductID] ASC)
);""",'dbo/Views/Recent.sql':'CREATE VIEW [dbo].[Recent] AS SELECT 1 AS [One];'}
        class Client:
            def __init__(self,api_base,token_environment,allowed_hosts,journal):pass
            def request(self,method,route,label=None):Client.route=route;return {}
            def finish(self,response,label):
                return {'body':{'definition':{'parts':[{'path':p,'payloadType':'InlineBase64',
                    'payload':base64.b64encode(t.encode()).decode()} for p,t in project.items()]}}}
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder)
            (folder/'destination.json').write_text(json.dumps({'apiBase':'https://api.fabric.microsoft.com/v1',
                'workspaceId':'ws','tokenEnvironment':'FABRIC_TOKEN'}))
            def run(*extra):
                argv=['plan.py','api','sql-definition','--config',str(folder/'destination.json'),
                      '--run',str(folder/'run'),'--label','sql',*extra]
                with patch('runtime.transport.Client',Client),patch.object(sys,'argv',argv),contextlib.redirect_stdout(io.StringIO()):
                    plan.main()
                return json.loads((folder/'run'/'result.json').read_text())
            self.assertEqual(run('--database','db1'),{'sqlDatabaseId':'db1','parts':project})
            self.assertEqual(Client.route,'/workspaces/ws/sqlDatabases/db1/getDefinition?format=sqlproj')
            table=run('--database','db1','--schema','dbo','--table','Product')['table']
            self.assertEqual([c['name'] for c in table['columns']],['ProductID','Code'])
            with self.assertRaisesRegex(ValueError,'requires --database'):run()
            with self.assertRaisesRegex(ValueError,'found 0'):run('--database','db1','--schema','dbo','--table','Missing')
            with self.assertRaisesRegex(ValueError,'together'):run('--database','db1','--schema','dbo')

if __name__=='__main__':unittest.main()
