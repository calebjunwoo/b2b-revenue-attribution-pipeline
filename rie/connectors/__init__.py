"""Read-only source connectors (W3~W4).

실제 HTTP 전송은 비활성(`DisabledTransport`). 테스트와 로컬 실행은 fixture 에서 만든
가짜 API(`rie.connectors.fake_apis`)로만 동작한다.
"""
