use bun_native_protocol::{Element, NodeId, Operation, Style, Tree};
use std::{hint::black_box, sync::Barrier, time::Instant};

fn id(value: u64) -> NodeId {
    NodeId::try_from(value).unwrap()
}

fn text() -> Element {
    Element::Text {
        accessible_live: None,
        text: "fixture".into(),
        style: Style::default(),
    }
}

fn container() -> Element {
    Element::Box {
        accessibility: Default::default(),
        style: Style::default(),
    }
}

fn main() {
    let mut report = serde_json::Map::new();
    for count in [1_usize, 4, 32, 0] {
        let mut tree = Tree::new(id(1));
        let operations = if count == 0 {
            tree = tree
                .prepare(
                    0,
                    vec![
                        Operation::Create {
                            node_id: id(2),
                            element: text(),
                        },
                        Operation::Insert {
                            parent_id: id(1),
                            child_id: id(2),
                            index: 0,
                        },
                    ],
                    1,
                )
                .unwrap()
                .tree;
            vec![Operation::Set {
                node_id: id(2),
                element: text(),
                expected_input_revision: None,
            }]
        } else {
            let mut operations = Vec::new();
            for index in 0..count {
                let node_id = id(index as u64 + 2);
                operations.push(Operation::Create {
                    node_id,
                    element: text(),
                });
                operations.push(Operation::Insert {
                    parent_id: id(1),
                    child_id: node_id,
                    index,
                });
            }
            operations
        };
        let mut samples = Vec::new();
        for round in 0..30 {
            let batches: Vec<_> = (0..256).map(|_| operations.clone()).collect();
            let started = Instant::now();
            for batch in batches {
                let prepared = tree
                    .prepare(
                        tree.revision(),
                        black_box(batch),
                        if count == 0 { 2 } else { 1 },
                    )
                    .unwrap();
                assert_eq!(
                    prepared.tree.nodes().count(),
                    if count == 0 { 2 } else { count + 1 }
                );
                black_box(prepared);
            }
            let nanos = started.elapsed().as_nanos();
            if round >= 5 {
                samples.push(nanos as u64);
            }
        }
        report.insert(
            if count == 0 {
                "set1".into()
            } else {
                format!("mount{count}")
            },
            samples.into(),
        );
    }
    for count in [32_usize, 1024] {
        let barrier = Barrier::new(4);
        let workers = std::thread::scope(|scope| {
            let mut handles = Vec::new();
            for _ in 0..4 {
                let barrier = &barrier;
                handles.push(scope.spawn(move || {
                    let tree = Tree::new(id(1));
                    let mut operations = Vec::new();
                    for index in 0..count {
                        let node_id = id(index as u64 + 2);
                        operations.push(Operation::Create {
                            node_id,
                            element: text(),
                        });
                        operations.push(Operation::Insert {
                            parent_id: id(1),
                            child_id: node_id,
                            index,
                        });
                    }
                    let mut samples = Vec::new();
                    for round in 0..30 {
                        let batches: Vec<_> = (0..16).map(|_| operations.clone()).collect();
                        barrier.wait();
                        let started = Instant::now();
                        for batch in batches {
                            let prepared = tree.prepare(0, black_box(batch), 1).unwrap();
                            assert_eq!(prepared.tree.nodes().count(), count + 1);
                            black_box(prepared);
                        }
                        let nanos = started.elapsed().as_nanos() as u64;
                        if round >= 5 {
                            samples.push(nanos);
                        }
                    }
                    samples
                }));
            }
            handles
                .into_iter()
                .map(|handle| handle.join().unwrap())
                .collect::<Vec<_>>()
        });
        let samples: Vec<u64> = (0..25)
            .map(|index| workers.iter().map(|worker| worker[index]).max().unwrap())
            .collect();
        report.insert(format!("parallel{count}"), samples.into());
    }
    for case in ["move_leaf", "move_subtree", "delete_leaf", "delete_subtree"] {
        let mut initial = Vec::new();
        for node in [2, 3, 4, 5] {
            initial.push(Operation::Create {
                node_id: id(node),
                element: if node == 4 { text() } else { container() },
            });
        }
        for (parent, child, index) in [(1, 2, 0), (1, 5, 1), (2, 3, 0), (3, 4, 0)] {
            initial.push(Operation::Insert {
                parent_id: id(parent),
                child_id: id(child),
                index,
            });
        }
        let tree = Tree::new(id(1)).prepare(0, initial, 1).unwrap().tree;
        let (operations, expected): (Vec<Operation>, usize) = match case {
            "move_leaf" | "move_subtree" => {
                let child = if case == "move_leaf" { 4 } else { 3 };
                let original = if case == "move_leaf" { 3 } else { 2 };
                (
                    (0..64)
                        .map(|index| Operation::Insert {
                            parent_id: id(if index % 2 == 0 { 5 } else { original }),
                            child_id: id(child),
                            index: 0,
                        })
                        .collect(),
                    5,
                )
            }
            "delete_leaf" => (vec![Operation::Delete { node_id: id(4) }], 4),
            "delete_subtree" => (vec![Operation::Delete { node_id: id(3) }], 3),
            _ => unreachable!(),
        };
        let mut samples = Vec::new();
        for round in 0..30 {
            let batches: Vec<_> = (0..32).map(|_| operations.clone()).collect();
            let started = Instant::now();
            for batch in batches {
                let prepared = tree.prepare(1, black_box(batch), 5).unwrap();
                assert_eq!(prepared.tree.nodes().count(), expected);
                black_box(prepared);
            }
            let nanos = started.elapsed().as_nanos() as u64;
            if round >= 5 {
                samples.push(nanos);
            }
        }
        report.insert(case.into(), samples.into());
    }
    println!("{}", serde_json::Value::Object(report));
}
