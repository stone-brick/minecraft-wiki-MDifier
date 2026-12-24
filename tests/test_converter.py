"""测试 converter.py"""

import base64

from minecraft_wiki_mdifier.converter import MarkdownConverter


class TestEncodeCacheValue:
    """实际使用的 TemplateExpander 缓存键编码器测试。"""

    def test_encode_never_contains_pipe(self):
        from minecraft_wiki_mdifier.template_expander import _encode_cache_value

        for value in ["a|b", "x|y|z", "key=value", "{}|[]", "中文|english"]:
            encoded = _encode_cache_value(value)
            assert "|" not in encoded

    def test_encode_decode_roundtrip(self):
        from minecraft_wiki_mdifier.template_expander import _encode_cache_value

        for value in ["simple", "a|b|c", "key=value", "123|456|789"]:
            encoded = _encode_cache_value(value)
            assert base64.urlsafe_b64decode(encoded).decode("utf-8") == value


class TestMarkdownConverter:
    def test_injected_cache_does_not_enable_persistence(self):
        converter = MarkdownConverter(lang="zh", template_cache={})
        assert converter._use_persistent_cache is False

    def test_marker_attributes_exist_and_have_defaults(self):
        converter = MarkdownConverter(lang="zh", use_persistent_cache=False)
        assert converter.template_marker_open == ":::{name}\n"
        assert converter.template_marker_close == "\n:::\n"

    def test_record_unresolved_is_exposed_by_property(self):
        converter = MarkdownConverter(lang="zh", use_persistent_cache=False)
        converter._record_unresolved("Trade uses")
        assert converter.unresolved_templates == frozenset({"Trade uses"})


class TestCancelThreadSafety:
    """cancel() 和 is_cancelled() 线程安全测试"""

    def test_cancel_is_thread_safe(self):
        import threading

        converter = MarkdownConverter(lang="zh", use_persistent_cache=False)
        converter._cancelled = False

        call_count = {"cancel": 0, "check": 0}
        results = []

        def cancel_repeatedly():
            for _ in range(100):
                converter.cancel()
                call_count["cancel"] += 1

        def check_cancelled_repeatedly():
            for _ in range(100):
                results.append(converter.is_cancelled())
                call_count["check"] += 1

        threads = [
            threading.Thread(target=cancel_repeatedly),
            threading.Thread(target=cancel_repeatedly),
            threading.Thread(target=check_cancelled_repeatedly),
            threading.Thread(target=check_cancelled_repeatedly),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert call_count["check"] == 200
        assert converter.is_cancelled() is True
