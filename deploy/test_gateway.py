import unittest
from gateway import HERE, render

PREFIX = '''server {
    listen 80;
    server_name _;
    location /api/ { proxy_pass http://api:3000; }
    location /admin/ { root /usr/share/nginx/html; try_files $uri $uri/ /admin/index.html; }
'''
SUFFIX = '''    location / { root /usr/share/nginx/html; try_files $uri $uri/ /index.html; }
}
'''


class GatewayTests(unittest.TestCase):
    def test_migration_and_repeat(self):
        for old in ('ai-legacy.conf', 'ai-v1.conf', 'ai.conf', None):
            with self.subTest(old=old):
                fragment = (HERE / old).read_text() if old else ''
                result = render(PREFIX + fragment + SUFFIX)
                self.assertEqual(result, PREFIX + (HERE / 'ai.conf').read_text() + SUFFIX)
                self.assertEqual(render(result), result)
                self.assertNotIn('proxy_pass http://web:', result)
                self.assertEqual(result.count('location = / {'), 1)
                self.assertEqual(result.count('location = /game/ {'), 1)
                self.assertEqual(result.count('location ^~ /ai/ {'), 1)

    def test_unknown_routes_are_preserved_by_refusal(self):
        for unknown in ('location = / { return 302 /other; }', 'location ^~ /ai/ { }',
                        'location /game/ { }', 'location / { }', '    # BEGIN anyi-ai gateway'):
            with self.subTest(unknown=unknown), self.assertRaises(ValueError):
                render(PREFIX + unknown + '\n' + SUFFIX)


if __name__ == '__main__':
    unittest.main()
