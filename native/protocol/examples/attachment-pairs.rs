use bun_native_protocol::{Element, NodeId, Operation, Style, Tree};
use std::{hint::black_box, time::Instant};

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
    println!("{}", serde_json::Value::Object(report));
}
