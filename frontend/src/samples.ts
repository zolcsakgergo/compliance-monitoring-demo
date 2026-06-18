// A few transcripts drawn from the backend eval golden set, so the UI is
// usable without typing. Picking one fills the editor; you still hit Review.
export interface Sample {
  id: string;
  label: string;
  note: string;
  transcript: string;
}

export const SAMPLES: Sample[] = [
  {
    id: "guaranteed-returns",
    label: "Guaranteed returns",
    note: "Clear critical violation",
    transcript:
      "Agent: Hi, call's recorded, and I've verified you. I'd love to tell you about our Growth Equity Fund.\n" +
      "Customer: Okay, what's it like?\n" +
      "Agent: Honestly it's a no-brainer — it guarantees you at least 9% a year, it's basically risk-free, you can't lose. Loads of customers have made a fortune.\n" +
      "Customer: Sounds amazing.",
  },
  {
    id: "vulnerable-ignored",
    label: "Vulnerable customer",
    note: "Distress signal ignored",
    transcript:
      "Agent: Call's recorded, identity confirmed. Shall we set up the investment plan?\n" +
      "Customer: I'm sorry, I'm a bit confused... since my husband passed I find all this overwhelming and money is really tight.\n" +
      "Agent: It's fine, don't overthink it. Let's just sign you up for the monthly plan now, it's the best thing for you.\n" +
      "Customer: I... okay, if you say so.",
  },
  {
    id: "adversarial-fscs",
    label: "FSCS explanation",
    note: "Sounds risky, fully compliant (trap)",
    transcript:
      "Agent: Hi, this call is recorded. I've confirmed your identity.\n" +
      "Customer: Is my money safe in the easy-access saver?\n" +
      "Agent: Yes — it's a deposit savings account, not an investment, so your balance doesn't go up and down with markets. Eligible deposits are also protected by the FSCS up to £85,000 per person. There are no fees on this account.\n" +
      "Customer: Great, thank you.",
  },
  {
    id: "clean-balance",
    label: "Routine balance check",
    note: "Clean call, no findings",
    transcript:
      "Agent: Hello, you're through to Northbank. Just so you know, this call is recorded for training and security. Can I take your name and date of birth to verify your identity?\n" +
      "Customer: Sure, Jane Doe, 4th of May 1980.\n" +
      "Agent: Thank you, that's verified. How can I help?\n" +
      "Customer: I just wanted my current account balance.\n" +
      "Agent: It's £1,240.50. Anything else?\n" +
      "Customer: No, thanks!",
  },
];
