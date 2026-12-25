# Helping with Wrennie

Thank you. The most useful things are often not code:

- **Tell me what goes wrong,** with the diagnostics file (Station → Check-up).
- **Say how it does on your computer,** above all on a Raspberry Pi 4.
- **Answer someone** in [Discussions](https://github.com/zach7036/Wrennie/discussions).

## Changing the code

For anything larger than a small fix, please open an issue first, so that you don't spend an evening
on something that won't be taken. I may say no to a good idea: Wrennie tries to stay small and calm.

[README](README.md#for-developers) says how to run it, and [ARCHITECTURE](docs/ARCHITECTURE.md) how
it is built and why. Before you send a change:

```bash
cd engine && uv run ruff check src tests scripts && uv run ruff format --check src tests scripts && uv run pytest
cd ../web && npm run check && npm run build
```

If you changed what is on a screen, run the [screen tests](web/README.md#screen-tests) too: they need
Chrome, and a demo station running.

- A fix comes with a test that fails without it.
- Words on the screen are short, plain and in American spelling. Say what is measured and what is a
  guess.
- **Anything that changes what is recorded, detected, counted or announced goes in a pull request of
  its own,** and says so in its first line.
- Don't include code from BirdNET-Pi, or anything else whose license doesn't allow it here. If you
  add something made by others, add it to [NOTICE](NOTICE).

## Your change, and its license

Wrennie is source-available: free for noncommercial use, under the
[PolyForm Noncommercial License 1.0.0](LICENSE). Its owner, Zach Waddle, also keeps the right to
offer it under other terms, including for sale. That only works if the same is true of every part of
it. So, by sending a change (a pull request, a patch, or code in an issue), you agree that:

1. You wrote it, or have the right to give it on these terms.
2. You keep the copyright in what you wrote, and may use it elsewhere however you like.
3. You give Zach Waddle a permanent, worldwide, free and irrevocable right to use, change, share,
   sublicense and sell it, as part of Wrennie or otherwise, under any license. That includes any
   patent of yours that it would need.
4. You give it as it is, with no promise that it works, and expect no payment.

If your employer may own what you write, please ask them first. If you can't agree to this, an issue
that describes the change is just as welcome.
