# -*- coding: utf-8 -*-

import logging
import json
import logging
import urllib.error
import urllib.parse
import urllib.request

import ask_sdk_core.utils as ask_utils

from ask_sdk_core.skill_builder import SkillBuilder
from ask_sdk_core.dispatch_components import AbstractRequestHandler
from ask_sdk_core.dispatch_components import AbstractExceptionHandler
from ask_sdk_core.handler_input import HandlerInput

from ask_sdk_model import Response

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# Set these values before deploying. Keep the token in the WOL_TOKEN
# environment variable rather than in source code.
WOL_URL = "https://YOUR-HOST.YOUR-TAILNET.ts.net/"
WOL_TOKEN = "REPLACE_WITH_YOUR_EXISTING_WOL_TOKEN"

# Socket-operation timeout, not a strict total request deadline.
HTTP_TIMEOUT_SECONDS = 4


def send_wake_request():
    """Send one authenticated POST and return the HTTP status."""
    url = urllib.parse.urlsplit(WOL_URL)

    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.password is not None
        or "YOUR-HOST" in WOL_URL
        or not WOL_TOKEN
        or WOL_TOKEN == "REPLACE_WITH_YOUR_EXISTING_WOL_TOKEN"
    ):
        raise ValueError("Invalid webhook configuration")

    body = json.dumps({
        "token": WOL_TOKEN,
        "action": "wol",
    }).encode("utf-8")

    request = urllib.request.Request(
        WOL_URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Content-Length": str(len(body)),
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(
            request,
            timeout=HTTP_TIMEOUT_SECONDS,
        ) as response:
            # Only inspect the status; do not download the response body.
            return response.status
    except urllib.error.HTTPError as error:
        # urllib raises HTTPError for non-success responses.
        # Return the status so the intent handler can handle it.
        status = error.code
        error.close()
        return status


class LaunchRequestHandler(AbstractRequestHandler):
    """Handler for Skill Launch."""
    def can_handle(self, handler_input):
        return ask_utils.is_request_type("LaunchRequest")(handler_input)

    def handle(self, handler_input):
        return (
            handler_input.response_builder
            .speak("Say, wake my computer.")
            .ask("Would you like me to wake your computer?")
            .response
        )


# say: ask computer wake to wake my computer
class WakeComputerIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return ask_utils.is_intent_name("WakeComputerIntent")(handler_input)

    def handle(self, handler_input):
        # type: (HandlerInput) -> Response
        def say(message):
            return (
                handler_input.response_builder
                .speak(message)
                .response
            )
        
        try:
            status = send_wake_request()
        except Exception:
            # Do not log the token, request body, or exception details.
            logger.warning("Wake endpoint connection or configuration failed.")
            return say("I could not reach the wake server. Please check the server and token.")

        if status == 200:
            return say("The wake request was sent.")

        if status == 429:
            return say("A wake request was sent recently. Please wait before trying again.")

        logger.warning("Wake endpoint returned HTTP status %s.", status)
        return say("The wake server could not complete the request.")


class HelpIntentHandler(AbstractRequestHandler):
    """Handler for Help Intent."""
    def can_handle(self, handler_input):
        # type: (HandlerInput) -> bool
        return ask_utils.is_intent_name("AMAZON.HelpIntent")(handler_input)

    def handle(self, handler_input):
        # type: (HandlerInput) -> Response
        return (
            handler_input.response_builder
            .speak("You can say, wake my computer.")
            .ask("Say, wake my computer, or stop.")
            .response
        )


class CancelOrStopIntentHandler(AbstractRequestHandler):
    """Single handler for Cancel and Stop Intent."""
    def can_handle(self, handler_input):
        # type: (HandlerInput) -> bool
        return (ask_utils.is_intent_name("AMAZON.CancelIntent")(handler_input) or
                ask_utils.is_intent_name("AMAZON.StopIntent")(handler_input))

    def handle(self, handler_input):
        # type: (HandlerInput) -> Response
        return (
            handler_input.response_builder
                .speak("Okay.")
                .response
        )


class FallbackIntentHandler(AbstractRequestHandler):
    """Single handler for Fallback Intent."""
    def can_handle(self, handler_input):
        # type: (HandlerInput) -> bool
        return ask_utils.is_intent_name("AMAZON.FallbackIntent")(handler_input)

    def handle(self, handler_input):
        # type: (HandlerInput) -> Response
        return (
            handler_input.response_builder
            .speak("I can wake your computer. Say, wake my computer.")
            .ask("Say, wake my computer, or stop.")
            .response
        )


class SessionEndedRequestHandler(AbstractRequestHandler):
    """Handler for Session End."""
    def can_handle(self, handler_input):
        # type: (HandlerInput) -> bool
        return ask_utils.is_request_type("SessionEndedRequest")(handler_input)

    def handle(self, handler_input):
        # type: (HandlerInput) -> Response

        # Any cleanup logic goes here.

        return handler_input.response_builder.response


class IntentReflectorHandler(AbstractRequestHandler):
    """The intent reflector is used for interaction model testing and debugging.
    It will simply repeat the intent the user said. You can create custom handlers
    for your intents by defining them above, then also adding them to the request
    handler chain below.
    """
    def can_handle(self, handler_input):
        # type: (HandlerInput) -> bool
        return ask_utils.is_request_type("IntentRequest")(handler_input)

    def handle(self, handler_input):
        # type: (HandlerInput) -> Response
        intent_name = ask_utils.get_intent_name(handler_input)
        speak_output = "You just triggered " + intent_name + "."

        return (
            handler_input.response_builder
                .speak(speak_output)
                # .ask("add a reprompt if you want to keep the session open for the user to respond")
                .response
        )


class CatchAllExceptionHandler(AbstractExceptionHandler):
    """Generic error handling to capture any syntax or routing errors. If you receive an error
    stating the request handler chain is not found, you have not implemented a handler for
    the intent being invoked or included it in the skill builder below.
    """
    def can_handle(self, handler_input, exception):
        # type: (HandlerInput, Exception) -> bool
        return True

    def handle(self, handler_input, exception):
        # type: (HandlerInput, Exception) -> Response
        logger.error(exception, exc_info=True)

        speak_output = "Sorry, I had trouble doing what you asked. Please try again."

        return (
            handler_input.response_builder
                .speak(speak_output)
                .ask(speak_output)
                .response
        )


sb = SkillBuilder()

sb.add_request_handler(LaunchRequestHandler())
sb.add_request_handler(WakeComputerIntentHandler())
sb.add_request_handler(HelpIntentHandler())
sb.add_request_handler(CancelOrStopIntentHandler())
sb.add_request_handler(FallbackIntentHandler())
sb.add_request_handler(SessionEndedRequestHandler())
sb.add_request_handler(IntentReflectorHandler()) # make sure IntentReflectorHandler is last so it doesn't override your custom intent handlers

sb.add_exception_handler(CatchAllExceptionHandler())

lambda_handler = sb.lambda_handler()
