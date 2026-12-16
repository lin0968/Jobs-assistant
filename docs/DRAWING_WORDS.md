# Drawing pad: words and what the child gets

<!-- written by tests/test_draw_vocab.py from vv/draw/words.json; do not edit by hand -->

The doodles come from Google's Quick, Draw! dataset. It has 345 categories; 318 of them are in the app. Many things children like are not in the dataset. Then the pad says so and offers the closest things as big cards:

> "Draw a dinosaur." - "I can't draw a dinosaur yet. Shall I draw a dragon or a crocodile?"  
> 「畫一隻恐龍。」-「我還不會畫恐龍耶。要不要畫龍，還是鱷魚？」

In short: 318 things can be drawn (with 1977 other names for them, English and Chinese), 549 more words are known but have no drawing, and 320 words are never drawn. An image model can fill the gaps later.

## 1. The 30 missing words we expect most often

| Child says | 中文 | We offer | 我們建議 |
|---|---|---|---|
| dinosaur | 恐龍 | dragon, crocodile | 龍、鱷魚 |
| unicorn | 獨角獸 | horse, rainbow | 馬、彩虹 |
| princess | 公主 | crown, mermaid, castle | 皇冠、美人魚、城堡 |
| robot | 機器人 | flying saucer, helicopter | 飛碟、直升機 |
| rocket | 火箭 | flying saucer, airplane | 飛碟、飛機 |
| heart | 愛心 | star, diamond, flower | 星星、鑽石、花 |
| balloon | 氣球 | hot air balloon, lollipop | 熱氣球、棒棒糖 |
| ghost | 鬼 | cloud, bat | 雲、蝙蝠 |
| monster | 怪獸 | dragon, octopus | 龍、章魚 |
| baby | 小寶寶 | teddy bear, face | 泰迪熊、臉 |
| girl | 女生 | mermaid, angel, face | 美人魚、天使、臉 |
| boy | 男生 | face, snowman | 臉、雪人 |
| mum | 媽媽 | flower, face | 花、臉 |
| dad | 爸爸 | face, car | 臉、車子 |
| person | 人 | face, angel, snowman | 臉、天使、雪人 |
| chicken | 雞 | duck, bird | 鴨子、小鳥 |
| egg | 雞蛋 | duck, bird, frying pan | 鴨子、小鳥、平底鍋 |
| fox | 狐狸 | dog, squirrel, raccoon | 狗、松鼠、浣熊 |
| koala | 無尾熊 | bear, panda, teddy bear | 熊、貓熊、泰迪熊 |
| excavator | 挖土機 | bulldozer, tractor | 推土機、拖拉機 |
| garbage truck | 垃圾車 | truck, bulldozer | 卡車、推土機 |
| Christmas tree | 聖誕樹 | tree, star | 樹、星星 |
| Santa Claus | 聖誕老人 | snowman, sock | 雪人、襪子 |
| Elsa | 愛莎 | crown, snowflake, castle | 皇冠、雪花、城堡 |
| Pikachu | 皮卡丘 | rabbit, lightning, mouse | 兔子、閃電、老鼠 |
| Hello Kitty | 凱蒂貓 | cat, bow | 貓、蝴蝶結 |
| Peppa Pig | 佩佩豬 | pig, house | 豬、房子 |
| Spider-Man | 蜘蛛人 | spider, cat | 蜘蛛、貓 |
| Doraemon | 哆啦A夢 | cat, door, helicopter | 貓、門、直升機 |
| Totoro | 龍貓 | owl, umbrella, rabbit | 貓頭鷹、雨傘、兔子 |

Famous characters are protected: the pad never draws or promises them, it only offers an ordinary thing that fits.

## 2. In the dataset, but not used

These drawings were unusable or unsuitable in the visual review, so the words are answered like missing words:

| Child says | 中文 | We offer | 我們建議 |
|---|---|---|---|
| aircraft carrier | 航空母艦 | cruise ship, airplane | 大船、飛機 |
| hurricane | 颱風 | tornado, cloud | 龍捲風、雲 |
| ocean | 大海 | whale, sailboat | 鯨魚、帆船 |
| river | 河 | fish, sailboat | 魚、帆船 |
| keyboard | 鍵盤 | computer, laptop | 電腦、筆電 |
| skyscraper | 摩天大樓 | house, castle | 房子、城堡 |
| elbow | 手肘 | arm | 手臂 |
| finger | 手指 | hand | 手 |

Left out from the start, not for children or not a thing one can ask for: rifle, cannon, sword, knife, axe, syringe, skull, jail, wine bottle, wine glass, lighter, matches, underwear, animal migration, camouflage, squiggle, stitches, line, goatee. (A line or a squiggle is answered with a zigzag.)

## 3. Other names for something we can draw

These get a drawing at once, because the picture shows what the child means. (Baby words, plurals and breeds such as puppy, kitty, 狗狗, 兔兔 are not listed.)

| Child says | 中文 | We draw | 我們畫 |
|---|---|---|---|
| boat | 船 | sailboat | 帆船 |
| ship | 輪船 | cruise ship | 大船 |
| turtle | 烏龜 | sea turtle | 海龜 |
| fire | 火 | campfire | 營火 |
| scooter | 機車 | motorbike | 摩托車 |
| jet | 噴射機 | airplane | 飛機 |
| UFO | 幽浮 | flying saucer | 飛碟 |
| pony | 小馬 | horse | 馬 |
| lamb | 小羊 | sheep | 綿羊 |
| rat | 老鼠 | mouse | 老鼠 |
| chimpanzee | 黑猩猩 | monkey | 猴子 |
| polar bear | 北極熊 | bear | 熊 |
| orca | 虎鯨 | whale | 鯨魚 |
| alligator | 鱷魚 | crocodile | 鱷魚 |
| toad | 蟾蜍 | frog | 青蛙 |
| goldfish | 金魚 | fish | 魚 |
| pigeon | 鴿子 | bird | 小鳥 |
| crow | 烏鴉 | bird | 小鳥 |
| moth | 飛蛾 | butterfly | 蝴蝶 |
| wasp | 虎頭蜂 | bee | 蜜蜂 |
| sunflower | 向日葵 | flower | 花 |
| cherry blossom | 櫻花 | flower | 花 |
| snow | 下雪 | snowflake | 雪花 |
| lake | 湖 | pond | 池塘 |
| thunder | 打雷 | lightning | 閃電 |
| hill | 山坡 | mountain | 山 |
| toast | 吐司 | bread | 麵包 |
| meat | 肉 | steak | 牛排 |
| biscuit | 餅乾 | cookie | 餅乾 |
| shirt | 上衣 | T-shirt | T恤 |
| jeans | 牛仔褲 | pants | 褲子 |
| sandals | 涼鞋 | flip flops | 拖鞋 |
| football | 足球 | soccer ball | 足球 |
| stuffed animal | 布偶 | teddy bear | 泰迪熊 |
| glass | 玻璃杯 | cup | 杯子 |
| desk | 書桌 | table | 桌子 |
| head | 人臉 | face | 臉 |
| palace | 皇宮 | castle | 城堡 |
| phone | 手機 | cell phone | 手機 |

A kind of thing gives one example of it, a different one each time:

| Child says | 中文 | We draw one of |
|---|---|---|
| animal | 動物 | cat, dog, rabbit, elephant, lion, bear, monkey, penguin, giraffe, pig, horse, panda |
| sea animal | 海洋動物 | fish, whale, dolphin, octopus, shark, sea turtle, crab |
| farm animal | 農場動物 | cow, pig, sheep, horse, duck |
| zoo animal | 野生動物 | lion, elephant, giraffe, monkey, panda, penguin, zebra, tiger |
| bug | 昆蟲 | butterfly, bee, ant, snail, spider |
| fruit | 水果 | apple, banana, strawberry, watermelon, grapes, pineapple, pear |
| vegetable | 蔬菜 | carrot, broccoli, onion, mushroom, potato |
| dessert | 甜點 | ice cream, cake, donut, cookie, lollipop |
| food | 食物 | pizza, hamburger, ice cream, apple, hot dog, cookie |
| ball | 球 | soccer ball, basketball, baseball |
| toy | 玩具 | teddy bear, soccer ball, train, car |
| vehicle | 交通工具 | car, bus, train, airplane, truck |
| shape | 形狀 | circle, square, triangle, star, hexagon |
| instrument | 樂器 | guitar, piano, drum, violin, trumpet |

## 4. Never drawn

Weapons, alcohol, cigarettes, drugs, underwear and nudity, blood and death, and swear words, in both languages. The pad does not repeat the word. It says "Let's draw something else!" and offers other things. A water gun and a toy gun count as weapons.

## 5. All words without a drawing

### Animals (76)

| Child says | 中文 | We offer | 我們建議 |
|---|---|---|---|
| dinosaur | 恐龍 | dragon, crocodile | 龍、鱷魚 |
| T. rex | 暴龍 | dragon, crocodile | 龍、鱷魚 |
| triceratops | 三角龍 | rhino, dragon | 犀牛、龍 |
| long-necked dinosaur | 長頸龍 | giraffe, dragon | 長頸鹿、龍 |
| pterodactyl | 翼龍 | dragon, bat, bird | 龍、蝙蝠、小鳥 |
| chicken | 雞 | duck, bird | 鴨子、小鳥 |
| chick | 小雞 | duck, bird | 鴨子、小鳥 |
| rooster | 公雞 | duck, parrot | 鴨子、鸚鵡 |
| turkey | 火雞 | duck, bird | 鴨子、小鳥 |
| goose | 鵝 | swan, duck | 天鵝、鴨子 |
| eagle | 老鷹 | owl, parrot, bird | 貓頭鷹、鸚鵡、小鳥 |
| peacock | 孔雀 | parrot, flamingo | 鸚鵡、紅鶴 |
| ostrich | 鴕鳥 | flamingo, bird | 紅鶴、小鳥 |
| toucan | 大嘴鳥 | parrot, bird | 鸚鵡、小鳥 |
| fox | 狐狸 | dog, squirrel, raccoon | 狗、松鼠、浣熊 |
| wolf | 狼 | dog, raccoon | 狗、浣熊 |
| koala | 無尾熊 | bear, panda, teddy bear | 熊、貓熊、泰迪熊 |
| deer | 鹿 | horse, giraffe | 馬、長頸鹿 |
| reindeer | 馴鹿 | horse, snowman | 馬、雪人 |
| hippo | 河馬 | rhino, elephant, pig | 犀牛、大象、豬 |
| goat | 山羊 | sheep, cow | 綿羊、牛 |
| gorilla | 大猩猩 | monkey, bear | 猴子、熊 |
| orangutan | 紅毛猩猩 | monkey | 猴子 |
| donkey | 驢子 | horse, zebra | 馬、斑馬 |
| leopard | 花豹 | tiger, cat, lion | 老虎、貓、獅子 |
| cheetah | 獵豹 | tiger, cat, lion | 老虎、貓、獅子 |
| panther | 黑豹 | cat, tiger | 貓、老虎 |
| hamster | 倉鼠 | mouse, squirrel | 老鼠、松鼠 |
| guinea pig | 天竺鼠 | mouse, hedgehog | 老鼠、刺蝟 |
| capybara | 水豚 | bear, mouse, hedgehog | 熊、老鼠、刺蝟 |
| mole | 土撥鼠 | mouse, hedgehog | 老鼠、刺蝟 |
| porcupine | 豪豬 | hedgehog | 刺蝟 |
| skunk | 臭鼬 | squirrel, raccoon | 松鼠、浣熊 |
| otter | 水獺 | squirrel, dolphin | 松鼠、海豚 |
| beaver | 海狸 | squirrel, mouse | 松鼠、老鼠 |
| platypus | 鴨嘴獸 | duck | 鴨子 |
| sloth | 樹懶 | monkey, bear | 猴子、熊 |
| red panda | 小貓熊 | panda, raccoon | 貓熊、浣熊 |
| anteater | 食蟻獸 | elephant, ant | 大象、螞蟻 |
| alpaca | 羊駝 | sheep, camel | 綿羊、駱駝 |
| llama | 駱馬 | camel, sheep | 駱駝、綿羊 |
| seal | 海豹 | dolphin, penguin | 海豚、企鵝 |
| sea lion | 海獅 | dolphin, penguin | 海豚、企鵝 |
| walrus | 海象 | whale, elephant | 鯨魚、大象 |
| jellyfish | 水母 | octopus, fish | 章魚、魚 |
| starfish | 海星 | star, octopus | 星星、章魚 |
| seahorse | 海馬 | fish, horse | 魚、馬 |
| shell | 貝殼 | snail, beach | 蝸牛、海灘 |
| shrimp | 蝦子 | lobster, crab | 龍蝦、螃蟹 |
| squid | 魷魚 | octopus | 章魚 |
| stingray | 魟魚 | fish, shark | 魚、鯊魚 |
| puffer fish | 河豚 | fish, hedgehog | 魚、刺蝟 |
| lizard | 蜥蜴 | crocodile, snake | 鱷魚、蛇 |
| gecko | 壁虎 | crocodile, snake | 鱷魚、蛇 |
| chameleon | 變色龍 | crocodile, dragon | 鱷魚、龍 |
| tadpole | 蝌蚪 | frog, fish | 青蛙、魚 |
| worm | 蚯蚓 | snake, snail | 蛇、蝸牛 |
| caterpillar | 毛毛蟲 | butterfly, snail, leaf | 蝴蝶、蝸牛、葉子 |
| ladybug | 瓢蟲 | bee, ant, butterfly | 蜜蜂、螞蟻、蝴蝶 |
| dragonfly | 蜻蜓 | butterfly, helicopter | 蝴蝶、直升機 |
| beetle | 甲蟲 | ant, spider | 螞蟻、蜘蛛 |
| rhinoceros beetle | 獨角仙 | rhino, ant | 犀牛、螞蟻 |
| firefly | 螢火蟲 | bee, butterfly, light bulb | 蜜蜂、蝴蝶、燈泡 |
| fly | 蒼蠅 | mosquito, bee | 蚊子、蜜蜂 |
| cockroach | 蟑螂 | ant, spider | 螞蟻、蜘蛛 |
| grasshopper | 蚱蜢 | ant, frog | 螞蟻、青蛙 |
| praying mantis | 螳螂 | ant, butterfly | 螞蟻、蝴蝶 |
| cicada | 蟬 | bee, butterfly | 蜜蜂、蝴蝶 |
| centipede | 蜈蚣 | ant, snake | 螞蟻、蛇 |
| bird's nest | 鳥巢 | bird, owl | 小鳥、貓頭鷹 |
| wings | 翅膀 | feather, butterfly, angel | 羽毛、蝴蝶、天使 |
| tail | 尾巴 | squirrel, monkey | 松鼠、猴子 |
| bone | 骨頭 | dog, leg | 狗、腿 |
| spider web | 蜘蛛網 | spider | 蜘蛛 |
| birdcage | 鳥籠 | bird, parrot | 小鳥、鸚鵡 |
| claw | 爪子 | crab, cat | 螃蟹、貓 |

### People (38)

| Child says | 中文 | We offer | 我們建議 |
|---|---|---|---|
| baby | 小寶寶 | teddy bear, face | 泰迪熊、臉 |
| boy | 男生 | face, snowman | 臉、雪人 |
| girl | 女生 | mermaid, angel, face | 美人魚、天使、臉 |
| child | 小朋友 | face, angel | 臉、天使 |
| person | 人 | face, angel, snowman | 臉、天使、雪人 |
| man | 男人 | face, moustache | 臉、翹鬍子 |
| woman | 女人 | face, mermaid | 臉、美人魚 |
| mum | 媽媽 | flower, face | 花、臉 |
| dad | 爸爸 | face, car | 臉、車子 |
| grandma | 奶奶 | flower, glasses | 花、眼鏡 |
| grandpa | 爺爺 | glasses, moustache | 眼鏡、翹鬍子 |
| family | 全家人 | house, smiley face | 房子、笑臉 |
| brother | 哥哥 | face, snowman | 臉、雪人 |
| little brother | 弟弟 | face, teddy bear | 臉、泰迪熊 |
| sister | 姊姊 | mermaid, face | 美人魚、臉 |
| little sister | 妹妹 | angel, face | 天使、臉 |
| friend | 好朋友 | smiley face, dog | 笑臉、狗 |
| myself | 我自己 | computer, smiley face | 電腦、笑臉 |
| teacher | 老師 | book, school bus | 書、校車 |
| student | 學生 | backpack, school bus | 書包、校車 |
| doctor | 醫生 | stethoscope, ambulance | 聽診器、救護車 |
| nurse | 護士 | stethoscope, bandage | 聽診器、OK繃 |
| dentist | 牙醫 | tooth, toothbrush | 牙齒、牙刷 |
| police officer | 警察 | police car, helicopter | 警車、直升機 |
| firefighter | 消防員 | fire truck, helmet | 消防車、安全帽 |
| soldier | 阿兵哥 | helmet, tent | 安全帽、帳篷 |
| farmer | 農夫 | tractor, cow, barn | 拖拉機、牛、穀倉 |
| chef | 廚師 | frying pan, birthday cake | 平底鍋、生日蛋糕 |
| pilot | 機長 | airplane, helicopter | 飛機、直升機 |
| captain | 船長 | sailboat, compass | 帆船、指南針 |
| cowboy | 牛仔 | hat, horse | 帽子、馬 |
| singer | 歌手 | microphone, guitar | 麥克風、吉他 |
| ballerina | 芭蕾舞者 | swan, shoe | 天鵝、鞋子 |
| clown | 小丑 | smiley face, hat | 笑臉、帽子 |
| mailman | 郵差 | mailbox, envelope | 信箱、信封 |
| worker | 工人 | hammer, helmet | 鐵鎚、安全帽 |
| driver | 司機 | bus, car | 公車、車子 |
| bride | 新娘 | crown, flower, birthday cake | 皇冠、花、生日蛋糕 |

### Fairy tales, robots, space (42)

| Child says | 中文 | We offer | 我們建議 |
|---|---|---|---|
| unicorn | 獨角獸 | horse, rainbow | 馬、彩虹 |
| flying horse | 飛馬 | horse, angel | 馬、天使 |
| princess | 公主 | crown, mermaid, castle | 皇冠、美人魚、城堡 |
| prince | 王子 | crown, castle, horse | 皇冠、城堡、馬 |
| king | 國王 | crown, castle | 皇冠、城堡 |
| queen | 女王 | crown, castle | 皇冠、城堡 |
| knight | 騎士 | castle, horse, helmet | 城堡、馬、安全帽 |
| pirate | 海盜 | sailboat, parrot, map | 帆船、鸚鵡、地圖 |
| ninja | 忍者 | star, face | 星星、臉 |
| superhero | 超級英雄 | lightning, star | 閃電、星星 |
| fairy | 小仙女 | angel, butterfly, mermaid | 天使、蝴蝶、美人魚 |
| witch | 巫婆 | broom, cat, owl | 掃把、貓、貓頭鷹 |
| wizard | 魔法師 | owl, star, hat | 貓頭鷹、星星、帽子 |
| ghost | 鬼 | cloud, bat | 雲、蝙蝠 |
| haunted house | 鬼屋 | house, bat | 房子、蝙蝠 |
| monster | 怪獸 | dragon, octopus | 龍、章魚 |
| troll | 怪物巨人 | dragon, frog | 龍、青蛙 |
| zombie | 殭屍 | face, bat | 臉、蝙蝠 |
| vampire | 吸血鬼 | bat, castle | 蝙蝠、城堡 |
| Egyptian mummy | 木乃伊 | bandage, face | OK繃、臉 |
| giant | 巨人 | castle, foot | 城堡、腳 |
| elf | 小矮人 | mushroom, hat | 蘑菇、帽子 |
| robot | 機器人 | flying saucer, helicopter | 飛碟、直升機 |
| alien | 外星人 | flying saucer, octopus | 飛碟、章魚 |
| rocket | 火箭 | flying saucer, airplane | 飛碟、飛機 |
| spaceship | 太空船 | flying saucer, airplane | 飛碟、飛機 |
| astronaut | 太空人 | moon, flying saucer, helmet | 月亮、飛碟、安全帽 |
| space | 太空 | star, moon, flying saucer | 星星、月亮、飛碟 |
| phoenix | 鳳凰 | parrot, flamingo | 鸚鵡、紅鶴 |
| treasure chest | 寶藏 | diamond, crown, map | 鑽石、皇冠、地圖 |
| magic wand | 魔法棒 | star, crown | 星星、皇冠 |
| shield | 盾牌 | helmet, castle | 安全帽、城堡 |
| Jesus | 耶穌 | angel, church, star | 天使、教堂、星星 |
| Buddha | 佛祖 | lantern, flower | 燈籠、花 |
| meteor | 隕石 | star, moon | 星星、月亮 |
| satellite | 人造衛星 | flying saucer, star | 飛碟、星星 |
| black hole | 黑洞 | circle, star | 圓形、星星 |
| Cupid | 丘比特 | angel | 天使 |
| the Nian monster | 年獸 | lion, dragon | 獅子、龍 |
| Chang'e | 嫦娥 | moon, rabbit | 月亮、兔子 |
| scarecrow | 稻草人 | hat, barn | 帽子、穀倉 |
| puppet | 木偶 | teddy bear, smiley face | 泰迪熊、笑臉 |

### Famous characters (89)

| Child says | 中文 | We offer | 我們建議 |
|---|---|---|---|
| Elsa | 愛莎 | crown, snowflake, castle | 皇冠、雪花、城堡 |
| Olaf | 雪寶 | snowman, snowflake | 雪人、雪花 |
| Pikachu | 皮卡丘 | rabbit, lightning, mouse | 兔子、閃電、老鼠 |
| Pokémon | 寶可夢 | dragon, mouse, sea turtle | 龍、老鼠、海龜 |
| Hello Kitty | 凱蒂貓 | cat, bow | 貓、蝴蝶結 |
| Kuromi | 酷洛米 | rabbit, bow | 兔子、蝴蝶結 |
| My Melody | 美樂蒂 | rabbit, flower | 兔子、花 |
| Cinnamoroll | 大耳狗 | dog, cloud | 狗、雲 |
| Pompompurin | 布丁狗 | dog, hat | 狗、帽子 |
| Peppa Pig | 佩佩豬 | pig, house | 豬、房子 |
| Mickey Mouse | 米老鼠 | mouse, smiley face | 老鼠、笑臉 |
| Minnie Mouse | 米妮 | mouse, bow | 老鼠、蝴蝶結 |
| Donald Duck | 唐老鴨 | duck | 鴨子 |
| Spider-Man | 蜘蛛人 | spider, cat | 蜘蛛、貓 |
| Batman | 蝙蝠俠 | bat, car | 蝙蝠、車子 |
| Superman | 超人 | lightning, star, airplane | 閃電、星星、飛機 |
| Ultraman | 超人力霸王 | lightning, star | 閃電、星星 |
| Anpanman | 麵包超人 | bread, smiley face | 麵包、笑臉 |
| Iron Man | 鋼鐵人 | helmet, airplane | 安全帽、飛機 |
| the Hulk | 綠巨人 | dumbbell, bear | 啞鈴、熊 |
| Captain America | 美國隊長 | star, circle | 星星、圓形 |
| Transformer | 變形金剛 | truck, car | 卡車、車子 |
| Doraemon | 哆啦A夢 | cat, door, helicopter | 貓、門、直升機 |
| Totoro | 龍貓 | owl, umbrella, rabbit | 貓頭鷹、雨傘、兔子 |
| Baby Shark | 鯊魚寶寶 | shark, fish | 鯊魚、魚 |
| Pinkfong | 碰碰狐 | dog, shark | 狗、鯊魚 |
| Paw Patrol | 汪汪隊 | dog, police car, fire truck | 狗、警車、消防車 |
| Bluey | Bluey | dog, house | 狗、房子 |
| SpongeBob | 海綿寶寶 | square, crab, pineapple | 正方形、螃蟹、鳳梨 |
| Patrick Star | 派大星 | star, smiley face | 星星、笑臉 |
| Mario | 瑪利歐 | mushroom, star, moustache | 蘑菇、星星、翹鬍子 |
| Yoshi | 耀西 | dragon, crocodile | 龍、鱷魚 |
| Sonic | 音速小子 | hedgehog, shoe | 刺蝟、鞋子 |
| Kirby | 星之卡比 | star, smiley face | 星星、笑臉 |
| Minecraft | 麥塊 | square, pig, house | 正方形、豬、房子 |
| Winnie the Pooh | 小熊維尼 | bear, bee | 熊、蜜蜂 |
| Tigger | 跳跳虎 | tiger | 老虎 |
| Qiaohu | 巧虎 | tiger, teddy bear | 老虎、泰迪熊 |
| Thomas the train | 湯瑪士小火車 | train | 火車 |
| Lightning McQueen | 閃電麥坤 | car, lightning | 車子、閃電 |
| Robocar Poli | 波力 | police car, fire truck, helicopter | 警車、消防車、直升機 |
| Super Wings | 超級飛俠 | airplane, helicopter | 飛機、直升機 |
| Tayo the bus | 小巴士Tayo | bus | 公車 |
| the Octonauts | 海底小縱隊 | octopus, submarine, penguin | 章魚、潛水艇、企鵝 |
| Minion | 小小兵 | banana, glasses | 香蕉、眼鏡 |
| Snow White | 白雪公主 | apple, crown, castle | 蘋果、皇冠、城堡 |
| Cinderella | 灰姑娘 | castle, shoe, crown | 城堡、鞋子、皇冠 |
| Rapunzel | 長髮公主 | castle, crown, flower | 城堡、皇冠、花 |
| Ariel | 小美人魚愛麗兒 | mermaid, fish | 美人魚、魚 |
| Moana | 莫娜 | sailboat, palm tree | 帆船、椰子樹 |
| Little Red Riding Hood | 小紅帽 | hat, basket | 帽子、籃子 |
| Stitch | 史迪奇 | dog, teddy bear | 狗、泰迪熊 |
| Simba | 辛巴 | lion | 獅子 |
| Nemo | 尼莫 | fish | 魚 |
| Dumbo | 小飛象 | elephant | 大象 |
| Judy Hopps | 茱蒂兔 | rabbit, police car | 兔子、警車 |
| Buzz Lightyear | 巴斯光年 | flying saucer, star | 飛碟、星星 |
| Woody | 胡迪 | hat, horse | 帽子、馬 |
| Toothless | 無牙 | dragon, bat | 龍、蝙蝠 |
| Godzilla | 哥吉拉 | dragon, crocodile | 龍、鱷魚 |
| Ninja Turtle | 忍者龜 | sea turtle, pizza | 海龜、披薩 |
| Harry Potter | 哈利波特 | owl, glasses, lightning | 貓頭鷹、眼鏡、閃電 |
| Baby Yoda | 尤達寶寶 | flying saucer, frog | 飛碟、青蛙 |
| KPop Demon Hunters | 獵魔女團 | microphone, tiger, star | 麥克風、老虎、星星 |
| Gabby's Dollhouse | 蓋比的娃娃屋 | cat, house | 貓、房子 |
| My Little Pony | 彩虹小馬 | horse, rainbow | 馬、彩虹 |
| Barbie | 芭比 | crown, shoe, flower | 皇冠、鞋子、花 |
| Snoopy | 史努比 | dog, house | 狗、房子 |
| Garfield | 加菲貓 | cat | 貓 |
| Miffy | 米菲兔 | rabbit | 兔子 |
| Tom and Jerry | 湯姆貓與傑利鼠 | cat, mouse | 貓、老鼠 |
| Angry Bird | 憤怒鳥 | bird, pig | 小鳥、豬 |
| Teletubby | 天線寶寶 | sun, television | 太陽、電視 |
| Dora | 愛探險的朵拉 | monkey, backpack, map | 猴子、書包、地圖 |
| CoComelon | CoComelon | watermelon, bus | 西瓜、公車 |
| Shaun the Sheep | 笑笑羊 | sheep | 綿羊 |
| the Monkey King | 孫悟空 | monkey, cloud | 猴子、雲 |
| Conan | 柯南 | glasses, bow | 眼鏡、蝴蝶結 |
| Shin-chan | 蠟筆小新 | smiley face, dog | 笑臉、狗 |
| Maruko | 櫻桃小丸子 | smiley face, flower | 笑臉、花 |
| Demon Slayer | 鬼滅之刃 | lightning, sun | 閃電、太陽 |
| Luffy | 魯夫 | hat, sailboat | 帽子、帆船 |
| Sumikko Gurashi | 角落生物 | bear, penguin, cat | 熊、企鵝、貓 |
| Chiikawa | 吉伊卡哇 | mouse, rabbit, cat | 老鼠、兔子、貓 |
| Labubu | 拉布布 | rabbit, teddy bear | 兔子、泰迪熊 |
| Rilakkuma | 拉拉熊 | bear, teddy bear | 熊、泰迪熊 |
| Gudetama | 蛋黃哥 | sun, smiley face | 太陽、笑臉 |
| OPEN-chan | OPEN小將 | dog, rainbow | 狗、彩虹 |
| Butt Detective | 屁屁偵探 | hat, book | 帽子、書 |

### Food and drink (70)

| Child says | 中文 | We offer | 我們建議 |
|---|---|---|---|
| egg | 雞蛋 | duck, bird, frying pan | 鴨子、小鳥、平底鍋 |
| milk | 牛奶 | cow, cup | 牛、杯子 |
| bubble tea | 珍珠奶茶 | cup, coffee cup | 杯子、咖啡杯 |
| juice | 果汁 | cup, apple, watermelon | 杯子、蘋果、西瓜 |
| soda | 汽水 | cup, popsicle | 杯子、冰棒 |
| water | 水 | cup, rain, pond | 杯子、雨、池塘 |
| tea | 茶 | teapot, cup | 茶壺、杯子 |
| cherry | 櫻桃 | strawberry, apple | 草莓、蘋果 |
| orange | 橘子 | apple, pear | 蘋果、梨子 |
| lemon | 檸檬 | pear, pineapple | 梨子、鳳梨 |
| peach | 桃子 | apple, pear | 蘋果、梨子 |
| mango | 芒果 | pear, pineapple | 梨子、鳳梨 |
| papaya | 木瓜 | pear, watermelon | 梨子、西瓜 |
| guava | 芭樂 | apple, pear | 蘋果、梨子 |
| kiwi | 奇異果 | potato, pear | 馬鈴薯、梨子 |
| dragon fruit | 火龍果 | pineapple, apple | 鳳梨、蘋果 |
| lychee | 荔枝 | strawberry, grapes | 草莓、葡萄 |
| coconut | 椰子 | palm tree | 椰子樹 |
| avocado | 酪梨 | pear | 梨子 |
| tomato | 番茄 | apple, strawberry | 蘋果、草莓 |
| corn | 玉米 | carrot, pineapple | 紅蘿蔔、鳳梨 |
| pumpkin | 南瓜 | watermelon, lantern | 西瓜、燈籠 |
| cabbage | 高麗菜 | broccoli, onion | 花椰菜、洋蔥 |
| cucumber | 小黃瓜 | green bean, carrot | 四季豆、紅蘿蔔 |
| eggplant | 茄子 | pear, carrot | 梨子、紅蘿蔔 |
| radish | 白蘿蔔 | carrot, potato | 紅蘿蔔、馬鈴薯 |
| chili pepper | 辣椒 | carrot, green bean | 紅蘿蔔、四季豆 |
| sweet potato | 地瓜 | potato | 馬鈴薯 |
| rice | 白飯 | spoon, fork | 湯匙、叉子 |
| rice ball | 飯糰 | sandwich, triangle | 三明治、三角形 |
| sushi | 壽司 | fish, sandwich | 魚、三明治 |
| lunch box | 便當 | sandwich, apple | 三明治、蘋果 |
| noodles | 麵條 | fork, pizza | 叉子、披薩 |
| soup | 湯 | spoon, mug | 湯匙、馬克杯 |
| dumpling | 水餃 | mushroom, bread | 蘑菇、麵包 |
| steamed bun | 包子 | bread, hamburger | 麵包、漢堡 |
| soup dumpling | 小籠包 | mushroom, bread | 蘑菇、麵包 |
| rice dumpling | 粽子 | triangle, sandwich | 三角形、三明治 |
| sweet rice ball | 湯圓 | circle, blueberry | 圓形、藍莓 |
| tofu | 豆腐 | square, bread | 正方形、麵包 |
| fries | 薯條 | hamburger, hot dog, potato | 漢堡、熱狗、馬鈴薯 |
| fried chicken | 炸雞 | hamburger, hot dog | 漢堡、熱狗 |
| chicken leg | 雞腿 | steak, hamburger | 牛排、漢堡 |
| sausage | 香腸 | hot dog, steak | 熱狗、牛排 |
| cheese | 起司 | mouse, pizza | 老鼠、披薩 |
| chocolate | 巧克力 | cookie, cake | 餅乾、蛋糕 |
| candy | 糖果 | lollipop, cookie | 棒棒糖、餅乾 |
| cotton candy | 棉花糖 | lollipop, cloud | 棒棒糖、雲 |
| cupcake | 杯子蛋糕 | cake, birthday cake | 蛋糕、生日蛋糕 |
| pancake | 鬆餅 | cookie, pizza | 餅乾、披薩 |
| egg crepe | 蛋餅 | pizza, sandwich | 披薩、三明治 |
| pie | 派 | pizza, cake | 披薩、蛋糕 |
| pineapple cake | 鳳梨酥 | pineapple, cookie | 鳳梨、餅乾 |
| macaron | 馬卡龍 | cookie, hamburger | 餅乾、漢堡 |
| croissant | 可頌 | bread | 麵包 |
| pudding | 布丁 | cake, ice cream | 蛋糕、冰淇淋 |
| jelly | 果凍 | ice cream, diamond | 冰淇淋、鑽石 |
| shaved ice | 剉冰 | ice cream, popsicle | 冰淇淋、冰棒 |
| ice cube | 冰塊 | popsicle, snowflake | 冰棒、雪花 |
| popcorn | 爆米花 | cookie, ice cream | 餅乾、冰淇淋 |
| honey | 蜂蜜 | bee, bear | 蜜蜂、熊 |
| ice cream truck | 冰淇淋車 | ice cream, truck | 冰淇淋、卡車 |
| McDonald's | 麥當勞 | hamburger, ice cream | 漢堡、冰淇淋 |
| salad | 沙拉 | broccoli, carrot | 花椰菜、紅蘿蔔 |
| butter | 奶油 | bread, cookie | 麵包、餅乾 |
| jam | 果醬 | strawberry, bread | 草莓、麵包 |
| gingerbread man | 薑餅人 | cookie, snowman | 餅乾、雪人 |
| gingerbread house | 薑餅屋 | house, cookie | 房子、餅乾 |
| candy cane | 拐杖糖 | lollipop | 棒棒糖 |
| night market | 夜市 | lollipop, hamburger, lantern | 棒棒糖、漢堡、燈籠 |

### Things that go (25)

| Child says | 中文 | We offer | 我們建議 |
|---|---|---|---|
| taxi | 計程車 | car, police car | 車子、警車 |
| garbage truck | 垃圾車 | truck, bulldozer | 卡車、推土機 |
| excavator | 挖土機 | bulldozer, tractor | 推土機、拖拉機 |
| crane | 吊車 | bulldozer, truck | 推土機、卡車 |
| cement truck | 水泥車 | truck, bulldozer | 卡車、推土機 |
| dump truck | 傾卸車 | truck, bulldozer | 卡車、推土機 |
| monster truck | 大腳車 | pickup truck, truck | 小貨車、卡車 |
| steamroller | 壓路機 | bulldozer, tractor | 推土機、拖拉機 |
| forklift | 堆高機 | truck, tractor | 卡車、拖拉機 |
| tank | 坦克車 | bulldozer, tractor | 推土機、拖拉機 |
| subway train | 捷運 | train, bus | 火車、公車 |
| high-speed train | 高鐵 | train | 火車 |
| train track | 鐵軌 | train | 火車 |
| tricycle | 三輪車 | bicycle | 腳踏車 |
| kick scooter | 滑板車 | skateboard, bicycle | 滑板、腳踏車 |
| cable car | 纜車 | mountain, bus | 山、公車 |
| drone | 無人機 | helicopter, airplane | 直升機、飛機 |
| pirate ship | 海盜船 | sailboat, cruise ship | 帆船、大船 |
| dragon boat | 龍舟 | canoe, dragon | 獨木舟、龍 |
| anchor | 船錨 | sailboat, cruise ship | 帆船、大船 |
| sled | 雪橇 | snowman, snowflake | 雪人、雪花 |
| carriage | 馬車 | horse, wheel | 馬、輪子 |
| road | 馬路 | car, traffic light | 車子、紅綠燈 |
| engine | 引擎 | car, train | 車子、火車 |
| wagon | 手推車 | wheel, bucket | 輪子、水桶 |

### Nature (24)

| Child says | 中文 | We offer | 我們建議 |
|---|---|---|---|
| earth | 地球 | moon, sun | 月亮、太陽 |
| planet | 星球 | moon, star, sun | 月亮、星星、太陽 |
| volcano | 火山 | mountain, campfire | 山、營火 |
| forest | 森林 | tree, mushroom | 樹、蘑菇 |
| island | 小島 | palm tree, beach | 椰子樹、海灘 |
| waterfall | 瀑布 | mountain, rainbow | 山、彩虹 |
| cave | 山洞 | mountain, bat | 山、蝙蝠 |
| desert | 沙漠 | cactus, camel | 仙人掌、駱駝 |
| iceberg | 冰山 | mountain, penguin | 山、企鵝 |
| sky | 天空 | cloud, sun, rainbow | 雲、太陽、彩虹 |
| night sky | 夜空 | moon, star | 月亮、星星 |
| wind | 風 | tornado, windmill | 龍捲風、風車 |
| underwater world | 海底世界 | fish, octopus, whale | 魚、章魚、鯨魚 |
| coral | 珊瑚 | fish, octopus | 魚、章魚 |
| stone | 石頭 | mountain, diamond | 山、鑽石 |
| rose | 玫瑰花 | flower | 花 |
| tulip | 鬱金香 | flower | 花 |
| lotus | 荷花 | flower, frog | 花、青蛙 |
| dandelion | 蒲公英 | flower, feather | 花、羽毛 |
| clover | 四葉草 | leaf, flower | 葉子、花 |
| bamboo | 竹子 | panda, leaf | 貓熊、葉子 |
| little plant | 小豆苗 | leaf, house plant | 葉子、盆栽 |
| acorn | 橡實 | squirrel, peanut | 松鼠、花生 |
| branch | 樹枝 | tree, leaf | 樹、葉子 |

### Places (30)

| Child says | 中文 | We offer | 我們建議 |
|---|---|---|---|
| playground | 遊戲場 | swing, slide, seesaw | 鞦韆、溜滑梯、翹翹板 |
| park | 公園 | tree, bench, swing | 樹、長椅、鞦韆 |
| amusement park | 遊樂園 | roller coaster, hot air balloon | 雲霄飛車、熱氣球 |
| zoo | 動物園 | lion, elephant, giraffe | 獅子、大象、長頸鹿 |
| farm | 農場 | barn, cow, tractor | 穀倉、牛、拖拉機 |
| aquarium | 水族館 | fish, shark, dolphin | 魚、鯊魚、海豚 |
| school | 學校 | school bus, book | 校車、書 |
| store | 商店 | house, basket | 房子、籃子 |
| train station | 車站 | train | 火車 |
| airport | 機場 | airplane | 飛機 |
| city | 城市 | house, traffic light, bus | 房子、紅綠燈、公車 |
| tower | 高塔 | Eiffel Tower, lighthouse, castle | 艾菲爾鐵塔、燈塔、城堡 |
| Taipei 101 | 台北101 | Eiffel Tower, castle | 艾菲爾鐵塔、城堡 |
| temple | 廟 | castle, lantern | 城堡、燈籠 |
| circus | 馬戲團 | elephant, lion, tent | 大象、獅子、帳篷 |
| igloo | 冰屋 | house, penguin | 房子、企鵝 |
| pyramid | 金字塔 | triangle, camel | 三角形、駱駝 |
| Statue of Liberty | 自由女神 | Eiffel Tower, crown | 艾菲爾鐵塔、皇冠 |
| sandcastle | 沙堡 | castle, beach | 城堡、海灘 |
| room | 房間 | bed, door | 床、門 |
| fountain | 噴水池 | pond, pool | 池塘、游泳池 |
| fire station | 消防局 | fire truck | 消防車 |
| police station | 警察局 | police car | 警車 |
| post office | 郵局 | mailbox, envelope | 信箱、信封 |
| bus stop | 公車站 | bus, bench | 公車、長椅 |
| garage | 車庫 | car, house | 車子、房子 |
| gate | 柵門 | fence, door | 籬笆、門 |
| wall | 牆壁 | fence, house | 籬笆、房子 |
| roof | 屋頂 | house | 房子 |
| chimney | 煙囪 | house, fireplace | 房子、壁爐 |

### At home (41)

| Child says | 中文 | We offer | 我們建議 |
|---|---|---|---|
| window | 窗戶 | house, door | 房子、門 |
| fridge | 冰箱 | oven, microwave | 烤箱、微波爐 |
| air conditioner | 冷氣 | fan, ceiling fan | 電風扇、吊扇 |
| bowl | 碗 | cup, spoon | 杯子、湯匙 |
| plate | 盤子 | circle, fork | 圓形、叉子 |
| chopsticks | 筷子 | fork, spoon | 叉子、湯匙 |
| bottle | 瓶子 | cup, vase | 杯子、花瓶 |
| box | 箱子 | cooler, square, suitcase | 冰桶、正方形、行李箱 |
| trash can | 垃圾桶 | bucket, broom | 水桶、掃把 |
| mirror | 鏡子 | picture frame, glasses | 相框、眼鏡 |
| comb | 梳子 | toothbrush, rake | 牙刷、耙子 |
| soap | 肥皂 | sink, bathtub | 水槽、浴缸 |
| bubble | 泡泡 | circle, bathtub | 圓形、浴缸 |
| shower | 蓮蓬頭 | bathtub, rain | 浴缸、雨 |
| toilet paper | 衛生紙 | toilet | 馬桶 |
| blanket | 棉被 | bed, pillow | 床、枕頭 |
| vacuum cleaner | 吸塵器 | broom, washing machine | 掃把、洗衣機 |
| hair dryer | 吹風機 | fan | 電風扇 |
| iron | 熨斗 | T-shirt | T恤 |
| lock | 鎖頭 | key, door | 鑰匙、門 |
| magnifying glass | 放大鏡 | glasses, binoculars | 眼鏡、望遠鏡 |
| telescope | 天文望遠鏡 | binoculars, star | 望遠鏡、星星 |
| microscope | 顯微鏡 | binoculars, eye | 望遠鏡、眼睛 |
| tablet | 平板電腦 | cell phone, laptop | 手機、筆電 |
| computer mouse | 滑鼠 | computer, laptop | 電腦、筆電 |
| piggy bank | 存錢筒 | pig, bag | 豬、包包 |
| money | 錢幣 | bag, diamond | 包包、鑽石 |
| fish tank | 魚缸 | fish, sea turtle | 魚、海龜 |
| wheelchair | 輪椅 | chair, wheel | 椅子、輪子 |
| stroller | 嬰兒車 | teddy bear, wheel | 泰迪熊、輪子 |
| poop | 便便 | toilet | 馬桶 |
| pee | 尿尿 | toilet | 馬桶 |
| fart | 屁 | cloud | 雲 |
| booger | 鼻屎 | nose | 鼻子 |
| mop | 拖把 | broom, bucket | 掃把、水桶 |
| towel | 毛巾 | bathtub, sink | 浴缸、水槽 |
| rope | 繩子 | snake | 蛇 |
| rug | 地毯 | couch, bed | 沙發、床 |
| faucet | 水龍頭 | sink, bathtub | 水槽、浴缸 |
| jar | 罐子 | vase, cup | 花瓶、杯子 |
| newspaper | 報紙 | book, envelope | 書、信封 |

### Clothes (21)

| Child says | 中文 | We offer | 我們建議 |
|---|---|---|---|
| dress | 洋裝 | T-shirt, crown, bow | T恤、皇冠、蝴蝶結 |
| skirt | 裙子 | shorts, T-shirt | 短褲、T恤 |
| gloves | 手套 | hand, sock | 手、襪子 |
| scarf | 圍巾 | sweater, hat | 毛衣、帽子 |
| boots | 靴子 | shoe, sock | 鞋子、襪子 |
| high heels | 高跟鞋 | shoe | 鞋子 |
| raincoat | 雨衣 | umbrella, jacket | 雨傘、外套 |
| tie | 領帶 | bow | 蝴蝶結 |
| mask | 面具 | face, smiley face | 臉、笑臉 |
| face mask | 口罩 | mouth, face | 嘴巴、臉 |
| ring | 戒指 | diamond, bracelet, necklace | 鑽石、手鍊、項鍊 |
| earrings | 耳環 | ear, necklace | 耳朵、項鍊 |
| pajamas | 睡衣 | T-shirt, bed | T恤、床 |
| swimsuit | 泳衣 | pool, shorts | 游泳池、短褲 |
| hair clip | 髮夾 | bow, flower | 蝴蝶結、花 |
| makeup | 化妝品 | lipstick | 口紅 |
| button | 鈕扣 | circle, T-shirt | 圓形、T恤 |
| pocket | 口袋 | pants, jacket | 褲子、外套 |
| zipper | 拉鍊 | jacket, zigzag | 外套、鋸齒線 |
| apron | 圍裙 | frying pan, T-shirt | 平底鍋、T恤 |
| diaper | 尿布 | shorts, teddy bear | 短褲、泰迪熊 |

### Toys, games, sports (32)

| Child says | 中文 | We offer | 我們建議 |
|---|---|---|---|
| balloon | 氣球 | hot air balloon, lollipop | 熱氣球、棒棒糖 |
| doll | 洋娃娃 | teddy bear, angel | 泰迪熊、天使 |
| kite | 風箏 | hot air balloon, parachute | 熱氣球、降落傘 |
| toy bricks | 積木 | house, castle, square | 房子、城堡、正方形 |
| puzzle | 拼圖 | square, teddy bear | 正方形、泰迪熊 |
| game controller | 遊戲機 | remote control, television | 遙控器、電視 |
| spinning top | 陀螺 | tornado, star | 龍捲風、星星 |
| dice | 骰子 | square, circle | 正方形、圓形 |
| chess piece | 西洋棋 | horse, castle | 馬、城堡 |
| trampoline | 彈跳床 | swing, bed | 鞦韆、床 |
| sandbox | 沙坑 | shovel, bucket | 鏟子、水桶 |
| ferris wheel | 摩天輪 | wheel, roller coaster | 輪子、雲霄飛車 |
| merry-go-round | 旋轉木馬 | horse, roller coaster | 馬、雲霄飛車 |
| rocking horse | 木馬 | horse, seesaw | 馬、翹翹板 |
| jump rope | 跳繩 | swing, skateboard | 鞦韆、滑板 |
| yo-yo | 溜溜球 | circle, wheel | 圓形、輪子 |
| volleyball | 排球 | soccer ball, basketball | 足球、籃球 |
| dodgeball | 躲避球 | basketball, soccer ball | 籃球、足球 |
| bowling | 保齡球 | soccer ball, basketball | 足球、籃球 |
| ping pong | 桌球 | tennis racquet | 網球拍 |
| badminton | 羽毛球 | tennis racquet, feather | 網球拍、羽毛 |
| surfboard | 衝浪板 | skateboard, beach | 滑板、海灘 |
| skis | 滑雪板 | snowman, mountain | 雪人、山 |
| snowball | 雪球 | snowman, snowflake | 雪人、雪花 |
| slime | 史萊姆 | smiley face, snail | 笑臉、蝸牛 |
| trophy | 獎盃 | crown, star | 皇冠、星星 |
| medal | 獎牌 | star, crown | 星星、皇冠 |
| whistle | 哨子 | trumpet, megaphone | 小喇叭、大聲公 |
| hula hoop | 呼拉圈 | circle, wheel | 圓形、輪子 |
| marble | 彈珠 | circle, soccer ball | 圓形、足球 |
| play dough | 黏土 | smiley face, snowman | 笑臉、雪人 |
| action figure | 公仔 | teddy bear, soccer ball | 泰迪熊、足球 |

### Music (10)

| Child says | 中文 | We offer | 我們建議 |
|---|---|---|---|
| music note | 音符 | piano, guitar | 鋼琴、吉他 |
| flute | 笛子 | clarinet, trumpet | 單簧管、小喇叭 |
| xylophone | 木琴 | piano, drum | 鋼琴、鼓 |
| ukulele | 烏克麗麗 | guitar, violin | 吉他、小提琴 |
| harmonica | 口琴 | trumpet, piano | 小喇叭、鋼琴 |
| accordion | 手風琴 | piano, trumpet | 鋼琴、小喇叭 |
| tambourine | 鈴鼓 | drum | 鼓 |
| erhu | 二胡 | violin, cello | 小提琴、大提琴 |
| guzheng | 古箏 | harp, piano | 豎琴、鋼琴 |
| bell | 鈴鐺 | alarm clock, megaphone | 鬧鐘、大聲公 |

### School and tools (14)

| Child says | 中文 | We offer | 我們建議 |
|---|---|---|---|
| pen | 筆 | pencil, marker, crayon | 鉛筆、彩色筆、蠟筆 |
| ruler | 尺 | pencil, eraser | 鉛筆、橡皮擦 |
| glue | 膠水 | scissors, pencil | 剪刀、鉛筆 |
| tape | 膠帶 | scissors | 剪刀 |
| paper | 紙 | envelope, book | 信封、書 |
| sticker | 貼紙 | star, smiley face, flower | 星星、笑臉、花 |
| stamp | 郵票 | envelope, postcard | 信封、明信片 |
| pencil case | 鉛筆盒 | pencil, backpack | 鉛筆、書包 |
| pencil sharpener | 削鉛筆機 | pencil | 鉛筆 |
| stapler | 釘書機 | paper clip | 迴紋針 |
| blackboard | 黑板 | crayon, book | 蠟筆、書 |
| card | 卡片 | envelope, postcard | 信封、明信片 |
| wrench | 扳手 | screwdriver, pliers | 螺絲起子、鉗子 |
| robot arm | 機器手臂 | arm, bulldozer | 手臂、推土機 |

### Body (8)

| Child says | 中文 | We offer | 我們建議 |
|---|---|---|---|
| hair | 頭髮 | face, beard | 臉、大鬍子 |
| body | 身體 | hand, face, leg | 手、臉、腿 |
| tongue | 舌頭 | mouth | 嘴巴 |
| eyebrow | 眉毛 | eye | 眼睛 |
| fingernail | 指甲 | hand, foot | 手、腳 |
| sad face | 哭臉 | face, smiley face | 臉、笑臉 |
| angry face | 生氣的臉 | face, smiley face | 臉、笑臉 |
| neck | 脖子 | giraffe, necklace | 長頸鹿、項鍊 |

### Shapes and signs (12)

| Child says | 中文 | We offer | 我們建議 |
|---|---|---|---|
| heart | 愛心 | star, diamond, flower | 星星、鑽石、花 |
| rectangle | 長方形 | square, triangle | 正方形、三角形 |
| oval | 橢圓形 | circle | 圓形 |
| pentagon | 五邊形 | hexagon, star | 六角形、星星 |
| cube | 正方體 | square | 正方形 |
| arrow | 箭頭 | triangle, traffic light | 三角形、紅綠燈 |
| cross | 十字架 | church, star | 教堂、星星 |
| spiral | 螺旋 | snail, lollipop | 蝸牛、棒棒糖 |
| dot | 點點 | circle | 圓形 |
| line | 線 | zigzag, square | 鋸齒線、正方形 |
| number | 數字 | circle, star | 圓形、星星 |
| letter | 字母 | circle, triangle | 圓形、三角形 |

### Holidays and parties (17)

| Child says | 中文 | We offer | 我們建議 |
|---|---|---|---|
| Santa Claus | 聖誕老人 | snowman, sock | 雪人、襪子 |
| Christmas tree | 聖誕樹 | tree, star | 樹、星星 |
| Christmas | 聖誕節 | snowman, candle, star | 雪人、蠟燭、星星 |
| gift | 禮物 | birthday cake, teddy bear | 生日蛋糕、泰迪熊 |
| birthday | 生日 | birthday cake, hot air balloon | 生日蛋糕、熱氣球 |
| Halloween | 萬聖節 | bat, spider, owl | 蝙蝠、蜘蛛、貓頭鷹 |
| firework | 煙火 | star, lightning | 星星、閃電 |
| sky lantern | 天燈 | hot air balloon, lantern | 熱氣球、燈籠 |
| Chinese New Year | 過年 | lantern, dragon | 燈籠、龍 |
| red envelope | 紅包 | envelope, lantern | 信封、燈籠 |
| firecracker | 鞭炮 | lantern, dragon | 燈籠、龍 |
| lion dance | 舞獅 | lion, dragon, drum | 獅子、龍、鼓 |
| mooncake | 月餅 | cookie, moon | 餅乾、月亮 |
| Moon Festival | 中秋節 | moon, rabbit | 月亮、兔子 |
| Easter | 復活節 | rabbit, basket | 兔子、籃子 |
| Mother's Day | 母親節 | flower, birthday cake | 花、生日蛋糕 |
| flag | 旗子 | castle, sailboat | 城堡、帆船 |
