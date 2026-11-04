import unittest
from unittest.mock import Mock, patch
import requests
from telegram_bot.config import BotConfig, ConfigurationError
from telegram_bot.handlers import authorized_message
from telegram_bot.transport import TelegramClient, TelegramError
from telegram_bot.__main__ import main


class TelegramScaffoldTests(unittest.TestCase):
    def config(self):
        return BotConfig.from_env({'TELEGRAM_BOT_ENABLED':'true','TELEGRAM_BOT_TOKEN':'test-token-not-a-real-secret','TELEGRAM_ALLOWED_USER_IDS':'123,456'})

    def test_disabled_by_default_and_no_implicit_network(self):
        with patch('requests.Session.post') as post:
            config=BotConfig.from_env({})
            self.assertFalse(config.enabled)
            with self.assertRaises(TelegramError):
                TelegramClient(config)
            with patch.dict('os.environ',{'TELEGRAM_BOT_ENABLED':'false','TELEGRAM_BOT_TOKEN':'','TELEGRAM_ALLOWED_USER_IDS':''}),patch('builtins.print'):
                self.assertEqual(main(),0)
            post.assert_not_called()

    def test_validation_and_no_token_in_repr(self):
        for environ in [
            {'TELEGRAM_BOT_ENABLED':'yes'},
            {'TELEGRAM_BOT_ENABLED':'true'},
            {'TELEGRAM_BOT_ENABLED':'true','TELEGRAM_BOT_TOKEN':'secret'},
            {'TELEGRAM_ALLOWED_USER_IDS':'@someone'},
            {'TELEGRAM_ALLOWED_USER_IDS':'-1'},
        ]:
            with self.assertRaises(ConfigurationError):
                BotConfig.from_env(environ)
        config=self.config()
        self.assertEqual(config.allowed_user_ids,frozenset({123,456}))
        self.assertNotIn(config.token,repr(config))

    def test_allowlist_private_messages_only(self):
        update={'update_id':9,'message':{'from':{'id':123,'is_bot':False},'chat':{'id':123,'type':'private'},'text':' https://youtu.be/BlYSx-jmsgE '}}
        message=authorized_message(update,self.config())
        self.assertEqual(message.user_id,123)
        self.assertEqual(message.text,'https://youtu.be/BlYSx-jmsgE')
        for change in [
            {'from':{'id':999}},
            {'from':{'id':123,'is_bot':True}},
            {'chat':{'id':123,'type':'group'}},
            {'chat':{'id':999,'type':'private'}},
            {'text':''},
        ]:
            self.assertIsNone(authorized_message({**update,'message':{**update['message'],**change}},self.config()))
        self.assertIsNone(authorized_message(update,BotConfig()))
        self.assertIsNone(authorized_message({},self.config()))

    def test_api_methods_are_explicit_and_restricted(self):
        client=TelegramClient(self.config())
        self.addCleanup(client.close)
        client._session=Mock()
        client._session.post.return_value=Mock(status_code=200,json=lambda:{'ok':True,'result':[]})
        self.assertEqual(client.get_updates(offset=10,timeout=25),[])
        call=client._session.post.call_args
        self.assertEqual(call.kwargs['json'],{'timeout':25,'allowed_updates':['message'],'offset':10})
        self.assertFalse(call.kwargs['allow_redirects'])
        with self.assertRaises(PermissionError):
            client.send_text(999,'text')
        self.assertEqual(client._session.post.call_count,1)

    def test_network_error_redacts_token_without_retry(self):
        client=TelegramClient(self.config())
        self.addCleanup(client.close)
        with patch.object(client._session,'post',side_effect=requests.ConnectionError('URL contains '+self.config().token)) as post:
            with self.assertRaises(TelegramError) as caught:
                client.get_me()
            self.assertEqual(post.call_count,1)
            self.assertNotIn(self.config().token,str(caught.exception))
            self.assertTrue(caught.exception.__suppress_context__)


if __name__ == '__main__':
    unittest.main()
