# How the city redesign app works

[Back to README](../README.md) · [Documentation Hub](README.md) · [Architecture](../ARCHITECTURE.md)

We start with a real city, propose changes, and show what those changes would mean for the people and buildings in harm's way. The first city is Valencia.

## 1. From real city to proposed city

```mermaid
flowchart LR
    A["Pick a city"] --> B["Load the real city and its hazard maps"]
    B --> C["Draw where buildings and people would move"]
    C --> D["See what changes under each hazard"]
    D --> E["Show the plan in a 3D tour"]
```

**What you see.** Open Valencia and turn on the river flood map. Draw new housing on safer ground. Then switch between **Today** and **Proposal** to see how the city and its exposure figures change.

## 2. Who does what behind the scenes

```mermaid
flowchart LR
    A["PangeAI<br/>Provides Earth data"] --> B["Our backend<br/>Collects and checks the files"]
    B --> C["Our project storage<br/>Keeps maps, plans and results"]
    C --> D["Web app<br/>Draw, compare and fly through"]
    D -->|"Save a design or ask for a comparison"| B
```

**Where the work happens.** The browser is where people use the app. Our backend downloads the data, remembers each design, and calculates the comparison. The 3D view uses one city model with two states. Our Docker setup is how the team runs the app on a laptop or hosts it elsewhere.

## 3. What the flood comparison means

```mermaid
flowchart TD
    Flood["Use the same modeled flood zone for both views"]
    Flood --> Today["Today<br/>10,000 people in the zone"]
    Flood --> Proposed["Proposal<br/>500 of those people move to housing outside the zone"]
    Proposed --> After["9,500 people in the zone"]
    Today --> Result["Compare exposure"]
    After --> Result
    Result --> Difference["500 fewer people exposed<br/>Same number of people in the city"]
```

*The numbers in this diagram are illustrative.* The viewer can show the evidence for the actual numbers. This comparison answers who would be inside the modeled zone after the move. A claim that a seawall changes the flood itself would need a separate model.

## 4. How three people can build it together

```mermaid
flowchart LR
    A["Person 1<br/>Builds what people see and click"] --> D["Shared Valencia example"]
    B["Person 2<br/>Builds the system that saves projects and runs requests"] --> D
    C["Person 3<br/>Prepares maps and checks the exposure math"] --> D
    D --> E["One working city tour"]
```

The team agrees on the shape of a saved proposal, a map layer, and a comparison result first. Then each person can work on their piece with the same Valencia example. The first time the pieces come together, the team should be able to change one proposal and explain one result from the map all the way back to its source.

[Technical architecture](../ARCHITECTURE.md) · [API Reference](API.md) · [City Impact Model](impact-model.md) · [Implementation plan](superpowers/plans/2026-12-05-multi-city-digital-twin.md)
