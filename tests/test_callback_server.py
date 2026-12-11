from unittest.mock import MagicMock, patch

import pytest
from werkzeug.datastructures import MultiDict

from libanaf.cli.callback_server import OAuthCallbackServer


def test_auth_server_init_ssl_error():
    """Test that OAuthCallbackServer raises an error if SSL is enabled without cert/key."""
    with pytest.raises(RuntimeError, match="When SSL is enabled, certificate file and key file are mandatory"):
        OAuthCallbackServer(use_ssl=True)


@patch("libanaf.cli.callback_server.make_server")
def test_auth_server_get_auth_response(mock_make_server):
    """Test that OAuthCallbackServer correctly handles a request and returns the response."""
    mock_server_instance = MagicMock()
    mock_make_server.return_value = mock_server_instance

    auth_server = OAuthCallbackServer(use_ssl=False)

    with patch("libanaf.cli.callback_server.Queue") as mock_queue_class:
        mock_queue_instance = MagicMock()
        mock_queue_instance.get.return_value = MultiDict([("code", "test_code")])
        mock_queue_class.return_value = mock_queue_instance

        response = auth_server.get_auth_response()

        assert response["code"] == "test_code"
        mock_server_instance.shutdown.assert_called_once()
