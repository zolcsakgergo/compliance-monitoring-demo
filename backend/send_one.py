"""Tiny smoke test: send one message and print the response."""

from providers import complete


def main():
    messages = [{"role": "user", "content": "Say hello in one short sentence."}]
    message = complete(messages)
    print(message.content)


if __name__ == "__main__":
    main()
