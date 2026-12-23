# Privacy

Last changed: 23 December 2026. This covers Rattle Litewait's command line, its Claude Code plugin and its VS Code extension.

- **We collect nothing.** There is no account, no tracking, no analytics and no crash reporting. Nobody behind this project receives your code,
  your prompts, your file names or anything else from your PC.
- **Everything runs on your PC.** The compiler, the proof checker and the plugin's two servers are local programs. They read and write the
  projects that you use them on, and keep their results there, in a folder named `.rattle-litewait`.
- **One connection to GitHub.** If you choose to install, the setup downloads a file from this project's GitHub releases. GitHub then sees what any
  download shows it, such as your IP address, under [GitHub's privacy statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement).
- **Claude is separate.** If you use this with Claude or another AI program, that program sees what its tools return, which includes code and errors
  from your project. Its own privacy terms cover that.
- **Deleting it.** Nothing is kept anywhere but on your PC. Delete `~/.rattle-litewait`, and the `.rattle-litewait` folders in your projects.

Rattle Studio, in `studio/`, is a separate web app that you would run on your own server. It stores accounts and projects there, and whoever runs it is
responsible for that data. Nobody runs one for this project.

Questions: [open an issue](https://github.com/hoxxveny/rattle-litewait/issues). Unofficial community project, not made by Anthropic.
