import unittest

from PIL import Image

from rear_legs import ROOT, rear_pair


def centered_view(source,center_x,center_y,zoom):
    width=1920
    height=round(width*source.height/source.width)
    step=source.width/(width*zoom)
    matrix=(step,0,source.width*(center_x-.5/zoom),
            0,step,source.height*(center_y-center_y/zoom))
    return source.transform((width,height),Image.Transform.AFFINE,
                            matrix,Image.Resampling.BILINEAR)


class RearLegTests(unittest.TestCase):
    def test_real_walk_from_both_feet_to_the_wider_rear_struts(self):
        views=(("before",.414),("advancing",.538),("after",.579))
        for name,expected_gap in views:
            with self.subTest(name=name), Image.open(ROOT/f"rear-struts-{name}.jpg") as view:
                center,gap=rear_pair(view)
                self.assertAlmostEqual(center,.542,delta=.012)
                self.assertAlmostEqual(gap,expected_gap,delta=.009)
                # The labels and red hull lamps still exist when either
                # physical foot is occluded. Neither is a two-foot fix.
                for left,right in ((.15,.42),(.65,.95)):
                    masked=view.copy()
                    masked.paste(0,(round(left*view.width),round(.345*view.height),
                                    round(right*view.width),round(.53*view.height)))
                    self.assertIsNone(rear_pair(masked))

    def test_stopped_rear_pair_at_approach_scales(self):
        with Image.open(ROOT/"rear-56m.jpg") as source:
            for width in (1920,3840):
                height=round(width*source.height/source.width)
                for zoom in (.85,1.,1.1,1.26,1.45):
                    with self.subTest(width=width,zoom=zoom):
                        step=source.width/(width*zoom)
                        matrix=(step,0,source.width*(1-1/zoom)/2,
                                0,step,source.height*(1-1/zoom)/2)
                        image=source.transform((width,height),Image.Transform.AFFINE,
                                               matrix,Image.Resampling.BILINEAR)
                        center,gap=rear_pair(image)
                        self.assertAlmostEqual(center,.5+.04*zoom,delta=.009)
                        self.assertAlmostEqual(gap,.325*zoom,delta=.009)

    def test_hangar_and_both_docking_labels_cannot_replace_either_foot(self):
        with Image.open(ROOT/"rear-56m.jpg") as source:
            for left,right in ((.33,.43),(.66,.77)):
                hidden=source.copy()
                hidden.paste(0,(round(hidden.width*left),round(hidden.height*.354),
                                round(hidden.width*right),round(hidden.height*.487)))
                self.assertIsNone(rear_pair(hidden))

    def test_partial_rear_feet_at_both_edges_are_still_trackable(self):
        views=(("rear-56m.jpg",.54,.45,.325,(2.4,2.6,2.8,3.),4.9),
               ("fb0036fb-6827-49dd-9f52-cb7e379c92ea.png",.559,.49,.671,
                (1.25,1.35,1.45,1.55),2.4))
        for name,cx,cy,ref_gap,zooms,absent in views:
            with Image.open(ROOT/name) as source:
                gaps=[]
                for z in zooms:
                    with self.subTest(name=name,zoom=z):
                        view=centered_view(source,cx,cy,z)
                        center,gap=rear_pair(view)
                        self.assertAlmostEqual(center,.5,delta=.01)
                        self.assertAlmostEqual(gap,ref_gap*z,delta=.012)
                        gaps.append(gap)
                self.assertEqual(gaps,sorted(gaps))
                self.assertIsNone(rear_pair(centered_view(source,cx,cy,absent)))

    def test_one_clipped_foot_cannot_establish_a_pair(self):
        with Image.open(ROOT/"rear-56m.jpg") as source:
            view=centered_view(source,.54,.45,2.8)
            for left,right in ((0,.20),(.80,1)):
                hidden=view.copy()
                hidden.paste(0,(round(view.width*left),round(view.height*.28),
                                round(view.width*right),round(view.height*.54)))
                self.assertIsNone(rear_pair(hidden))

    def test_front_leg_and_lowered_lift_do_not_extend_the_rear_approach(self):
        for name in ("approach-before-call.jpg","front-leg-restart.jpg",
                     "near.jpg","lowered-side.jpg"):
            with self.subTest(name=name), Image.open(ROOT/name) as frame:
                self.assertIsNone(rear_pair(frame))
