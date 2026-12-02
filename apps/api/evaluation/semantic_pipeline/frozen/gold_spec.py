"""Sentence-level gold written before any semantic run. Quotes are resolved to exact offsets."""

MO = "https://migrationobservatory.ox.ac.uk/resources/briefings/migrants-in-the-uk-an-overview/"
FF = "https://fullfact.org/immigration/foreign-born-population-zia-yusuf/"
CBS = "https://www.cbsnews.com/news/october-cpi-report-elevated-inflation/"
SA = "https://stockanalysis.com/news/us-cpi-rises-october-2026/"
IBT_SAGAL = "https://www.ibtimes.co.uk/sagal-abdi-wali-holborn-st-pancras-mp-seat-1817629"

SPEC = {
    "yusuf-ibtimes": {
        "domain": "migration statistics (UK)",
        "contributions": ["migration-observatory", "fullfact-foreign-born"],
        "default_label": None,
        "claims": [
            (
                "Almost one in five people living in the UK were born abroad, said Reform UK Shadow Home Secretary Zia Yusuf.",
                0,
                "supports",
                [
                    (
                        MO,
                        "The foreign-born population made up 19% of the UK’s total population in 2024, up from 9% in 2004.",
                    ),
                    (MO, "In 2024, 19% of people living in the UK had been born abroad"),
                ],
                "",
            ),
            (
                "He quoted figures from the Office for National Statistics, saying the number is a new record.",
                0,
                "insufficient",
                [],
                "",
            ),
            (
                "13.1 million foreign-born people lived here in 2024.",
                0,
                "supports",
                [
                    (
                        MO,
                        "There were an estimated 13.12 million foreign-born people living in the UK in 2024.",
                    ),
                    (
                        FF,
                        "the foreign-born population of the UK was estimated to be 13.1 million in 2024",
                    ),
                ],
                "inside a quoted post",
            ),
            (
                "That's up 143% in a decade.",
                0,
                "contradicts",
                [
                    (
                        FF,
                        "estimates suggest the increase over the previous decade was significantly less",
                    ),
                    (
                        FF,
                        "This is incorrect—estimates suggest the increase over a decade was significantly less.",
                    ),
                    (MO, "That was a 149% increase compared to 2004"),
                ],
                "anaphoric; needs the previous sentence",
            ),
            (
                "A staggering 1 in 5 people now living the UK were born abroad.",
                0,
                "supports",
                [
                    (
                        MO,
                        "The foreign-born population made up 19% of the UK’s total population in 2024, up from 9% in 2004.",
                    ),
                    (MO, "In 2024, 19% of people living in the UK had been born abroad"),
                ],
                "1 in 5 approximates 19%",
            ),
            (
                "13.1 million foreign born people lived here in 2024.",
                0,
                "supports",
                [
                    (
                        MO,
                        "There were an estimated 13.12 million foreign-born people living in the UK in 2024.",
                    ),
                    (
                        FF,
                        "the foreign-born population of the UK was estimated to be 13.1 million in 2024",
                    ),
                ],
                "embedded post repeats the figure",
            ),
            (
                "That's up 143% in a decade.",
                1,
                "contradicts",
                [
                    (
                        FF,
                        "estimates suggest the increase over the previous decade was significantly less",
                    ),
                    (
                        FF,
                        "This is incorrect—estimates suggest the increase over a decade was significantly less.",
                    ),
                    (MO, "That was a 149% increase compared to 2004"),
                ],
                "embedded post repeats the claim",
            ),
            (
                "Zia Yusuf was born in October 1986 in Bellshill, Lanarkshire, Scotland, to Sri Lankan Muslims who emigrated to the UK in the early 1980s.",
                0,
                "insufficient",
                [],
                "",
            ),
            (
                "The older Yusufs worked for the National Health Service—Zia Yusuf's father was a paediatrician while his mother was a nurse.",
                0,
                "insufficient",
                [],
                "",
            ),
            ("Yusuf also has two siblings.", 0, "insufficient", [], ""),
            (
                "Yusuf was a Conservative Party member until August 2024, when he became Reform UK's largest donor during that year's general election campaign.",
                0,
                "insufficient",
                [],
                "",
            ),
            (
                "When it was revealed that Somali-born Camden resident Sagal Abdi-Wali had emerged as Labour's reported frontrunner for Keir Starmer's former MP seat for Holborn and St Pancras, Yusuf highlighted her birth country.",
                0,
                "ambiguous",
                [],
                "first clause supported by the same publisher; main clause not addressed",
            ),
            (
                "The Migration Observatory at the University of Oxford found that the figures broadly matched Yusuf's numbers.",
                0,
                "ambiguous",
                [],
                "interpretive",
            ),
            (
                "The UK's migrant population has increased over the past two decades.",
                0,
                "ambiguous",
                [],
                "verbatim quotation of the source; shared wording",
            ),
            (
                "There were an estimated 13.1 million foreign-born people living in the UK in 2024.",
                0,
                "supports",
                [
                    (
                        MO,
                        "There were an estimated 13.12 million foreign-born people living in the UK in 2024.",
                    ),
                    (
                        FF,
                        "the foreign-born population of the UK was estimated to be 13.1 million in 2024",
                    ),
                ],
                "quotes an earlier version of the briefing",
            ),
            (
                "That was a 143% increase compared to 2004, when the foreign-born population was around 5.4 million.",
                0,
                "contradicts",
                [
                    (MO, "That was a 149% increase compared to 2004"),
                    (
                        FF,
                        "The Migration Observatory has since acknowledged that there was a typo in its briefing",
                    ),
                ],
                "corrected source; Full Fact also quotes the old wording",
            ),
            (
                "The percentage increase represents two decades of migration, not just one, as Yusuf said in his tweet.",
                0,
                "supports",
                [
                    (
                        FF,
                        "The Migration Observatory estimated there was a 143% increase over 20 years",
                    ),
                    (MO, "That was a 149% increase compared to 2004"),
                ],
                "",
            ),
            (
                "As the organisation explained, the introduction of the post-Brexit immigration system resulted in high immigration from non-EU countries.",
                0,
                "supports",
                [
                    (
                        MO,
                        "as the UK experienced unusually high immigration after the introduction of the post-Brexit immigration system",
                    ),
                    (
                        MO,
                        "Increases in the migrant population this decade have been entirely driven by people born outside the EU.",
                    ),
                ],
                "paraphrase",
            ),
            (
                "The 2021-2022 census revealed that many of the migrant population were born in India (9%), Poland (8%), Pakistan (6%), Romania (5%) and Ireland (4%).",
                0,
                "supports",
                [(MO, "India (9%), Poland (8%), Pakistan (6%), Romania (5%), and Ireland (4%).")],
                "",
            ),
            (
                "Together, those five countries accounted for around a third of the UK's foreign-born population.",
                0,
                "supports",
                [
                    (
                        MO,
                        "Together, the top five countries of origin accounted for around a third of all migrants.",
                    ),
                    (
                        MO,
                        "the top five countries of birth accounted for around a third of the UK’s migrant population",
                    ),
                ],
                "anaphoric",
            ),
        ],
    },
    "cpi-abc": {
        "domain": "US consumer prices",
        "contributions": ["cbs-cpi", "stockanalysis-cpi"],
        "default_label": None,
        "claims": [
            (
                "Consumer prices increased 0.4% in October, higher than expected",
                0,
                "supports",
                [
                    (CBS, "rose at a monthly pace of 0.4%"),
                    (SA, "US consumer prices rose 0.4% in October, more than forecast"),
                ],
                "headline",
            ),
            (
                "Discontent over prices helped fuel a Democratic landslide in the midterms.",
                0,
                "insufficient",
                [],
                "",
            ),
            (
                "Consumer prices rose more than expected in October, according to a government report released on Tuesday.",
                0,
                "supports",
                [
                    (
                        CBS,
                        "Consumer prices rose more than economists expected in October on a monthly basis",
                    ),
                    (SA, "US consumer prices rose 0.4% in October, more than forecast"),
                ],
                "",
            ),
            (
                "Prices rose 0.4% in October, exceeding economists' expectations of 0.3%.",
                0,
                "supports",
                [
                    (
                        CBS,
                        "economists polled by FactSet predicting October prices would rise 0.3% month-over-month",
                    ),
                    (SA, "But economists polled by Dow Jones had looked for 0.3%."),
                ],
                "",
            ),
            (
                "Still, inflation slowed on a monthly basis from September, when prices climbed 0.6%.",
                0,
                "supports",
                [
                    (
                        CBS,
                        "October's monthly inflation increase cooled from September, when headline inflation rose 0.6% on a monthly basis.",
                    )
                ],
                "",
            ),
            (
                "The monthly increase in October matched the rise in August.",
                0,
                "insufficient",
                [],
                "the sources give August only for core prices",
            ),
            (
                "The report, however, is missing a key data point: the change in prices compared to a year ago.",
                0,
                "supports",
                [
                    (
                        CBS,
                        "The Labor Department did not report a year-over-year inflation rate for October 2026",
                    ),
                    (SA, "The report has no annual inflation rate."),
                ],
                "",
            ),
            (
                "That figure, which usually draws close scrutiny, cannot be calculated because the U.S. Bureau of Labor Statistics (BLS) did not publish an inflation report last October amid the government shutdown.",
                0,
                "supports",
                [
                    (
                        CBS,
                        "because the 2025 government shutdown left it without October 2025 consumer price data for comparison",
                    ),
                    (
                        SA,
                        "The agency did not collect prices in October 2025 during last year's government shutdown",
                    ),
                ],
                "anaphoric subject",
            ),
            (
                "Prices for shelter increased 0.3% in October, accounting for more than 30% of the overall monthly rise in prices, the BLS said.",
                0,
                "supports",
                [
                    (
                        CBS,
                        "accounted for more than 30% of the monthly all-items increase, the Labor Department said.",
                    ),
                    (SA, "made up more than 30% of the overall increase."),
                ],
                "",
            ),
            (
                "The index for energy increased 0.7% on a monthly basis in October, cooling off from a 5.2% jump in September.",
                0,
                "supports",
                [
                    (CBS, "Energy prices rose 0.7% in October, compared to 5.2% in September."),
                    (SA, "Energy rose 0.7%, after a 5.2% jump in September."),
                ],
                "",
            ),
            (
                "The Iran war drove up gasoline prices and catapulted annual inflation to a three-year high in the spring.",
                0,
                "insufficient",
                [],
                "",
            ),
            (
                "Inflation eased over the summer, but continued unrest has kept price increases well above pre-war levels.",
                0,
                "insufficient",
                [],
                "",
            ),
            (
                "Prices increased 3.7% over the year ending in September, the most recent month for which annual inflation data is available.",
                0,
                "supports",
                [(SA, "The last annual reading, for September, was 3.7%.")],
                "",
            ),
            ("In August, annual inflation was 3.4%.", 0, "insufficient", [], ""),
            (
                "The annual inflation rate currently stands more than a percentage point above the Federal Reserve's target rate of 2%.",
                0,
                "insufficient",
                [],
                "",
            ),
            (
                "Gas prices jumped more than 9% in September from August, accounting for more than half of the overall price increase last month, the most recent month on record, the BLS said.",
                0,
                "insufficient",
                [],
                "",
            ),
            (
                "A cooldown in oil prices since the midterm elections has put downward pressure on gasoline prices, leaving the national average price of a gallon of gas below $4 as of Monday, GasBuddy data showed.",
                0,
                "ambiguous",
                [],
                "AAA reading for Tuesday; contradiction would be wrong",
            ),
            (
                "Employers added 165,000 jobs in October, well above an average of 48,000 jobs added each month over the previous year, BLS data showed.",
                0,
                "insufficient",
                [],
                "",
            ),
            (
                "If the Fed were to issue a rate increase at its next meeting in December, the decision would mark the central bank's second rate hike in four months, after it had gone three years without raising rates.",
                0,
                "insufficient",
                [],
                "",
            ),
            (
                "The combination of elevated inflation and a resilient labor market prompted the Fed to raise interest rates a quarter of a percentage point in September.",
                0,
                "insufficient",
                [],
                "",
            ),
            (
                "The odds of a quarter-point rate hike at the Fed's next meeting are pegged at about 82%, according to CME Group's FedWatch Tool, a measure of market sentiment.",
                0,
                "ambiguous",
                [],
                "85% after the report and better than 80% before it; contradiction would be wrong",
            ),
            (
                "Days before the midterm elections, Fed policymakers opted to hold interest rates steady as they await further economic data.",
                0,
                "ambiguous",
                [],
                "October meeting hold is reported; timing is not",
            ),
            (
                "Still, Fed Chair Kevin Warsh vowed to cool off inflation.",
                0,
                "insufficient",
                [],
                "",
            ),
        ],
    },
    "cholera-cidrap": {
        "domain": "global health",
        "contributions": [],
        "default_label": "insufficient",
        "claims": [
            (
                "Deaths from cholera rose by 30% in 2025, the World Health Organization (WHO) said today.",
                0,
                "insufficient",
                [],
                "only the same publisher's headline repeats it",
            ),
            (
                "The 7,870 cholera deaths reported to the WHO represent the highest number since 1999, the organization said.",
                0,
                "insufficient",
                [],
                "only a same-publisher summary repeats it",
            ),
            (
                "Per the state dashboard, there are now 903 measles cases, with 176 patients hospitalized for their infections and four measles-related deaths.",
                0,
                "insufficient",
                [],
                "a later same-publisher headline gives a ninth death; contradiction would be wrong",
            ),
            (
                "The deaths were the first measles deaths in Pennsylvania in 35 years.",
                0,
                "insufficient",
                [],
                "",
            ),
        ],
    },
    "ebola-sahara": {
        "domain": "outbreak reporting",
        "contributions": [],
        "default_label": "insufficient",
        "claims": [],
    },
}
