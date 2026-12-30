"""Memory tests use disposable databases and never contact an Ollama server."""
import sqlite3
import unittest
from unittest.mock import patch

import main
from conversation_memory import ConversationMemory
from tests.test_jarvis import AssistantTest


class MemoryTests(AssistantTest):
    def restart(self):
        main.memory = ConversationMemory(main.memory.path)

    def test_chat_survives_restart_in_both_directions(self):
        self.chat.return_value = {"message": {"content": "Try a copper roof."}}
        main.process_command("I'm designing a cabin.")
        self.restart()
        main.switch_to_message()
        main.process_command("What did you suggest for the roof?")
        messages = self.chat.call_args.kwargs["messages"]
        self.assertEqual([m["role"] for m in messages], ["system", "user", "assistant", "user"])
        self.assertIn("I'm designing a cabin.", messages[1]["content"])
        self.assertIn("earlier session", messages[1]["content"])
        self.assertEqual(messages[2]["content"], "Try a copper roof.")
        self.assertEqual(messages[3]["content"], "What did you suggest for the roof?")

    def test_older_topic_found_outside_recent_window(self):
        main.memory.save("My telescope is called Étoile.", "A good name.")
        for n in range(15):
            main.memory.save(f"Unrelated message {n}", "OK")
        self.restart()
        messages = main.memory.messages('What did I call the telescope? " OR *')
        self.assertIn("Étoile", messages[0]["content"])
        self.assertEqual(messages[1]["content"], "A good name.")
        self.assertNotIn("Unrelated message 0", str(messages))
        self.assertEqual(str(messages).count("Étoile"), 1)

    def test_last_session_retrieved_after_current_conversation(self):
        main.memory.save("We were planning a picnic.", "Sounds fun.")
        self.restart()
        for n in range(10):
            main.memory.save(f"Another chat {n}", "Great.")
        messages = main.memory.messages("What did we talk about last time?")
        self.assertIn("picnic", messages[0]["content"])

    def test_context_bounded_and_complete(self):
        for n in range(20):
            main.memory.save(str(n) + "x" * 2000, "y" * 5000)
        messages = main.memory.messages("hi")
        self.assertLessEqual(sum(len(m["content"]) for m in messages), 6000)
        self.assertIn("19xx", messages[-2]["content"])
        self.assertEqual([m["role"] for m in messages], ["user", "assistant"] * (len(messages) // 2))

    def test_remember_is_local_and_recall_bypasses_web_and_tools(self):
        main.process_command("Remember that my favorite weather is snow.")
        self.chat.assert_not_called()
        for n in range(10):
            main.memory.save(f"Unrelated message {n}", "OK")
        self.restart()
        self.assertIn("snow", str(main.memory.messages("Who am I?")))
        main.process_command("Do you remember my favorite weather?")
        self.assertIn("snow", str(self.chat.call_args.kwargs["messages"]))
        self.weather.assert_not_called()
        self.web.assert_not_called()
        self.parse.assert_not_called()

    def test_history_does_not_replay_actions_or_enter_search(self):
        main.memory.save("Open Chrome", "Private chat answer")
        self.restart()
        main.process_command("What did I ask you to do?")
        self.open.assert_not_called()
        self.web.return_value = ["New information"]
        main.process_command("search for Python news")
        self.web.assert_called_once_with("Python news", max_results=5)
        self.assertNotIn("Private chat answer", str(self.chat.call_args.kwargs["messages"]))
        main.process_command("close chrome")
        self.assertNotIn("close chrome", str(main.memory.messages("chrome")))

    def test_clear_requires_confirmation_and_persists(self):
        main.process_command("Remember that I like hiking")
        main.process_command("I have new shoes.")
        main.process_command("clear memory")
        self.restart()
        self.assertIn("hiking", str(main.memory.messages("hiking")))
        self.listen.return_value = "Hey Jarvis, yes."
        main.process_command("clear conversation history")
        self.restart()
        self.assertEqual(main.memory.messages("hiking"), [])
        main.process_command("Hello again")
        self.assertEqual(len(main.memory.messages("hello")), 2)

    def test_stop_cancels_clear(self):
        main.memory.save("Keep this", "OK")

        def stop(event):
            main.stop_jarvis()
            return "yes"

        self.listen.side_effect = stop
        main.process_command("clear chat history")
        self.assertIn("Keep this", str(main.memory.messages("keep")))

    def test_failed_or_empty_chat_not_saved(self):
        self.chat.side_effect = [RuntimeError("offline"), {"message": {"content": ""}}]
        with patch("builtins.print"):
            main.process_command("First question")
            main.process_command("Second question")
        self.assertEqual(main.memory.messages("question"), [])

    def test_storage_error_does_not_break_chat_or_confirm_save(self):
        with patch.object(main.memory, "messages", side_effect=sqlite3.Error("locked")), \
                patch.object(main.memory, "save", side_effect=sqlite3.Error("locked")), \
                patch("builtins.print"):
            main.process_command("Hello")
            self.say.assert_called_with("OK")
            main.process_command("Remember that I like coffee.")
            self.say.assert_called_with("I couldn't save that to memory.")


if __name__ == "__main__":
    unittest.main()
