# SaveOnGamesBot

SaveOnGamesBot is the program that reads the stores' prices for [SaveOnGames](../README.md), a site that compares what Portuguese stores charge for games and consoles. Its requests say `SaveOnGamesBot/1.0`, with a link to this page.

## What it reads

- The store's catalogue pages for games and consoles, or the data the store's own site loads for them.
- Some product pages, for what the catalogue doesn't show: the release date, the edition's contents and the photos.

From each product it keeps the name, platform, edition, price, crossed-out price, stock, release date and the address of the store's page. From the product pages it also keeps the description, the data sheet (such as publisher or genre) and the photos' addresses, and SaveOnGames shows the description on the game's page. Every result on SaveOnGames links to the store's page, where people buy.

## How often and how gently

- Twice a day, around 06:00 and 18:00 Lisbon time, and never again within 8 hours of a run that went well.
- One request at a time, at least 3 seconds apart plus up to 2 more at random, or longer if the store's robots.txt asks for a longer `Crawl-delay`.
- At most 600 requests per store per run.
- It never fetches a page that the store's robots.txt disallows for it.
- A 403 or 429 answer, to a page or to robots.txt, ends that store's run, and the store is left alone for 24 hours. It never tries to get past a block.

## To stop it, or to talk to us

- To stop it reading your store, or part of it, add a group for it to your robots.txt. It is matched by the name `SaveOnGamesBot`:

  ```
  User-agent: SaveOnGamesBot
  Disallow: /
  ```

- To ask for something else, such as fewer requests, a product feed instead of the pages, or different conditions, write to [contacto@saveongames.pt](mailto:contacto@saveongames.pt) or [open an issue](https://github.com/Barbaaz/SaveOnGames/issues) in this repository.
